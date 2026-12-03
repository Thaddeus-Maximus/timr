from datetime import date

import pytest

from timr import billing
from timr.api import Timer
from timr.writes_billing import (add_payment, create_bill, create_fixed_bid, create_item,
                                 send_bill, set_item_status, save_client, void_bill)


@pytest.fixture
def client_root(seeded):
    save_client(seeded, "THF", {"name": "THF Inc", "address": "1 Main St", "prefixes": ["THF"],
                                "rate": 100, "terms": "net15", "markup": 10})
    return seeded


def test_create_bill_groups_hours_and_items(client_root):
    create_item(client_root, {"date": "2026-12-01", "description": "Hose reel",
                              "client": "THF", "amount": 40, "vendor": "Store"})
    number = create_bill(client_root, ["Thad.md:1", "Thad.md:2", "items/2026-12-01-hose-reel.md"])
    assert number == "INV-0001"
    bill = billing.load_bill(client_root, number)
    assert bill["status"] == "draft"
    assert bill["entries"] == ["Thad.md:1", "Thad.md:2"]
    assert bill["items"] == ["items/2026-12-01-hose-reel.md"]
    assert len(bill["lines"]) == 3           # THF, THF/SSACT, item
    assert all(l["amount"] > 0 for l in bill["lines"])
    assert bill["due"] > bill["issued"]
    send_bill(client_root, number)
    assert Timer(client_root).item("2026-12-01-hose-reel")["status"] == "billed"
    assert Timer(client_root).item("2026-12-01-hose-reel")["bill"] == number
    assert billing.load_item(client_root, "2026-12-01-hose-reel")["bill"] == number
    assert billing.bill_totals(bill)["balance"] == billing.bill_totals(bill)["subtotal"]


def test_bill_status_lifecycle_and_released_entries(client_root):
    number = create_bill(client_root, ["Thad.md:1"])
    assert Timer(client_root, "Thad").entry("Thad.md:1")["billed_by"] == ""
    send_bill(client_root, number)
    assert Timer(client_root, "Thad").entry("Thad.md:1")["billed_by"] == number
    assert Timer(client_root, "Thad").entry("Thad.md:1")["status"] == "billed"
    raw = (client_root / "Thad.md").read_text(encoding="utf-8").splitlines()[0]
    assert "#billed" in raw and f"[bill: {number}]" in raw
    add_payment(client_root, number, "2026-12-03", 25.0, "check")
    b = Timer(client_root).bill(number)
    assert b["paid"] == 25.0 and b["balance"] == round(b["subtotal"] - 25, 2)
    void_bill(client_root, number)
    assert Timer(client_root, "Thad").entry("Thad.md:1")["billed_by"] == ""
    assert Timer(client_root, "Thad").entry("Thad.md:1")["status"] == "pending"
    raw = (client_root / "Thad.md").read_text(encoding="utf-8").splitlines()[0]
    assert "#billed" not in raw and "[bill:" not in raw


def test_create_fixed_bid(client_root):
    with (client_root / "Thad.md").open("a", encoding="utf-8") as f:
        f.write("@2026-12-01 09:00-10:00 THF/FIXED-2026 - setup\n")
    number = create_fixed_bid(client_root, "THF", "THF/FIXED-2026", "Phase 1", 5000,
                              deposit=1000, issued=date(2026, 12, 2), terms="net30")
    bill = billing.load_bill(client_root, number)
    assert bill["project"] == "THF/FIXED-2026"
    assert bill["entries"] == ["Thad.md:4"]
    assert any(l["kind"] == "item" and l["amount"] == 5000 for l in bill["lines"])
    hidden = [l for l in bill["lines"] if l["kind"] == "hours"]
    assert hidden and all(l["show"] is False for l in hidden)
    totals = billing.bill_totals(bill)
    assert (totals["subtotal"], totals["paid"], totals["balance"]) == (5000, 1000, 4000)


def test_item_status_and_receipt(client_root):
    stem = create_item(client_root, {"date": "2026-12-01", "description": "Materials",
                                     "client": "THF", "amount": 20},
                       receipt_name="receipt.jpg", receipt_data=b"fake-image")
    item = billing.load_item(client_root, stem)
    assert item["receipt"] == f"{stem}.jpg"
    assert (client_root / "items" / item["receipt"]).read_bytes() == b"fake-image"
    set_item_status(client_root, stem, "ate")
    assert billing.load_item(client_root, stem)["status"] == "ate"
