import pytest

from timr import billing
from timr.api import Timer
from timr.server import App, Form, Redirect
from timr.writes_billing import save_client


@pytest.fixture
def app_with_client(seeded):
    save_client(seeded, "THF", {"name": "THF Inc", "address": "1 Main St",
                                "prefixes": ["THF"], "rate": 100})
    return App(Timer(seeded))


def test_bills_default_to_active_only(app_with_client):
    app = app_with_client
    for number, status in (("INV-0001", "paid"), ("INV-0002", "draft")):
        billing.save_bill(app_with_client.timer.root, number,
                          {"number": number, "client": "THF", "status": status})
    app_with_client.timer.refresh()
    active = app.dispatch("GET", "/bills", {}, Form({}), {})
    assert "INV-0002" in active and "INV-0001" not in active
    everything = app.dispatch("GET", "/bills", {"status": "all"}, Form({}), {})
    assert "INV-0001" in everything and "INV-0002" in everything


def test_billing_pages(app_with_client):
    app = app_with_client
    assert "THF Inc" in app.dispatch("GET", "/clients", {}, Form({}), {})
    assert "Billable items" in app.dispatch("GET", "/items", {}, Form({}), {})
    assert "Outstanding" in app.dispatch("GET", "/bills", {}, Form({}), {})
    assert "New client" in app.dispatch("GET", "/clients/new", {}, Form({}), {})
    assert "New item" in app.dispatch("GET", "/items/new", {}, Form({}), {})


def test_item_upload_and_receipt(app_with_client):
    app = app_with_client
    with pytest.raises(Redirect):
        app.dispatch("POST", "/items/new", {}, Form({
            "date": ["2026-12-01"], "description": ["Materials"], "client": ["THF"],
            "amount": ["25"], "status": ["pending"]}),
            {"receipt": ("scan.jpg", b"image-bytes")})
    items = app.timer.items()
    assert len(items) == 1 and items[0]["receipt"] == "2026DEC01-materials.jpg"
    kind, path = app.dispatch("GET", "/items/2026DEC01-materials/receipt", {}, Form({}), {})
    assert kind == "file" and path.read_bytes() == b"image-bytes"


def test_delete_draft_bill(app_with_client):
    app = app_with_client
    with pytest.raises(Redirect) as r:
        app.dispatch("POST", "/bills/new", {}, Form({"refs": ["Thad.md:1"]}), {})
    number = r.value.url.rsplit("/", 2)[-2]
    assert (app_with_client.timer.root / "bills" / f"{number}.md").exists()
    with pytest.raises(Redirect):
        app.dispatch("POST", f"/bills/{number}/delete", {}, Form({}), {})
    assert not (app_with_client.timer.root / "bills" / f"{number}.md").exists()


def test_show_checkbox_parsing_with_unchecked_rows():
    form = Form({
        "kind": ["hours", "hours", "item"],
        "description": ["hidden", "welding", "materials"],
        "show": ["0", "0", "1", "0", "1"],   # row 1 unchecked, rows 2-3 checked
    })
    lines = App._lines_from_form(form)
    assert [bool(l["show"]) for l in lines] == [False, True, True]


def test_fixed_bid_form_and_creation(app_with_client):
    app = app_with_client
    assert "New fixed bid" in app.dispatch("GET", "/bills/new-fixed", {}, Form({}), {})
    with pytest.raises(Redirect) as r:
        app.dispatch("POST", "/bills/new-fixed", {}, Form({
            "client": ["THF"], "job": ["THF/FIXED-2026"], "description": ["Phase 1"],
            "total": ["5000"], "deposit": ["1000"], "issued": ["2026-12-02"]}), {})
    number = r.value.url.rsplit("/", 2)[-2]
    bill = app.timer.bill(number)
    assert bill["project"] == "THF/FIXED-2026"
    assert bill["balance"] == 4000


def test_bill_create_edit_send_pdf(app_with_client):
    app = app_with_client
    with pytest.raises(Redirect) as r:
        app.dispatch("POST", "/bills/new", {}, Form({"refs": ["Thad.md:1"]}), {})
    number = r.value.url.rsplit("/", 2)[-2]
    edit = app.dispatch("GET", f"/bills/{number}/edit", {}, Form({}), {})
    assert "Edit" in edit and "net30" in edit

    form = Form({"client": ["THF"], "terms": ["net15"], "issued": ["2026-12-02"],
                 "notes": ["thank you"], "kind": ["hours", "item"],
                 "description": ["", "Materials"], "hours": ["1"], "rate": ["100"],
                 "qty": [""], "unit_price": [""], "amount": [""],
                 "show": ["0", "1", "0", "0"]})
    app.timer.refresh()
    with pytest.raises(Redirect):
        app.dispatch("POST", f"/bills/{number}/edit", {}, form, {})
    bill = app.timer.bill(number)
    assert bill["terms"] == "net15" and len(bill["lines"]) == 2
    assert bool(bill["lines"][0]["show"]) and not bool(bill["lines"][1]["show"])

    with pytest.raises(Redirect):
        app.dispatch("POST", f"/bills/{number}/send", {}, Form({}), {})
    assert app.timer.bill(number)["status"] == "sent"
    assert app.timer.for_user("Thad").entry("Thad.md:1")["billed_by"] == number

    ctype, body = app.dispatch("GET", f"/bills/{number}/pdf", {}, Form({}), {})
    assert ctype == "application/pdf" and body[:4] == b"%PDF"
