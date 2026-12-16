import pytest

from timr import billing
from timr.api import Timer
from timr.server import App, Form, Redirect
from timr.writes_billing import create_bill, save_client, send_bill, void_bill
from timr.writes_mileage import create_trip, set_status


def test_client_mileage_rates(root):
    save_client(root, "THF", {"prefixes": ["THF"], "mileage_rate": 0.65,
                              "mileage_rates": {"2025": 0.6, "2026": 0.7}})
    c = billing.load_client(root, "THF")
    assert billing.mileage_rate(c, 2025) == 0.6
    assert billing.mileage_rate(c, 2026) == 0.7
    assert billing.mileage_rate(c, 2027) == 0.65


def test_trip_storage_and_status(root):
    save_client(root, "THF", {"prefixes": ["THF"], "mileage_rate": 0.7})
    stem = create_trip(root, {"date": "2026-12-01", "vehicle": "truck",
                              "start_miles": 1000, "end_miles": 1012,
                              "start_time": "09:00", "end_time": "10:00",
                              "client": "THF", "description": "site visit"})
    trip = billing.load_mileage(root, stem)
    assert stem == "2026DEC01-site-visit"
    assert billing.mileage_numbers(trip) == (12.0, 0.0)
    set_status(root, stem, "ate")
    Timer(root).refresh()
    assert Timer(root).mileage()[0]["status"] == "ate"


def test_mileage_billing(root):
    save_client(root, "THF", {"prefixes": ["THF"], "mileage_rate": 0.7})
    stem = create_trip(root, {"date": "2026-12-01", "vehicle": "truck",
                              "start_miles": 1000, "end_miles": 1012,
                              "client": "THF", "description": "site visit"})
    number = create_bill(root, [f"mileage/{stem}.md"])
    bill = billing.load_bill(root, number)
    assert bill["mileage"] == [f"mileage/{stem}.md"]
    line = next(l for l in bill["lines"] if l["kind"] == "mileage")
    assert line["miles"] == 12 and line["amount"] == 8.4
    send_bill(root, number)
    assert Timer(root).trip(stem)["status"] == "billed"
    void_bill(root, number)
    assert Timer(root).trip(stem)["status"] == "pending"


def test_mileage_record_route(root):
    app = App(Timer(root))
    with pytest.raises(Redirect):
        app.dispatch("POST", "/mileage/new", {}, Form({
            "date": ["2026-12-01"], "vehicle": ["truck"],
            "start_miles": ["1000"], "end_miles": ["1012"],
            "start_time": ["09:00"], "end_time": ["10:00"],
            "client": ["THF"], "description": ["site visit"], "next": ["/"]}), {})
    assert Timer(root).mileage()[0]["id"] == "2026DEC01-site-visit"
