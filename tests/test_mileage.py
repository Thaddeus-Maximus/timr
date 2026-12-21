import pytest

from timr import billing
from timr.api import Timer
from timr.server import App, Form, Redirect
from timr.writes_billing import create_bill, save_client, send_bill, void_bill
from timr.writes_mileage import create_trip, set_status, stop_trip


def test_client_mileage_rates(root):
    save_client(root, "THF", {"prefixes": ["THF"], "mileage_rate": 0.65,
                              "mileage_rates": {"2025": 0.6, "2026": 0.7}})
    c = Timer(root).client("THF")
    assert billing.mileage_rate(c, 2025) == 0.6
    assert billing.mileage_rate(c, 2026) == 0.7
    assert billing.mileage_rate(c, 2027) == 0.65


def test_trip_storage_and_status(root):
    save_client(root, "THF", {"prefixes": ["THF"], "mileage_rate": 0.7})
    ref, ident = create_trip(root, {"date": "2026-12-01", "vehicle": "truck",
                                    "start_miles": 1000, "end_miles": 1012,
                                    "start_time": "09:00", "end_time": "10:00",
                                    "client": "THF", "description": "site visit"})
    t = Timer(root)
    assert ref == f"m{ident}"
    assert t.trip(ref)["miles"] == 12.0
    set_status(root, ref, "ate")
    assert Timer(root).trip(ref)["status"] == "ate"


def test_open_trip_can_be_stopped(root):
    ref, _ = create_trip(root, {"date": "2026-12-01", "vehicle": "truck",
                                "start_miles": 1000, "start_time": "09:00",
                                "client": "THF", "description": "site visit"})
    assert Timer(root).trip(ref)["open"]
    assert len(Timer(root).open_trips()) == 1
    t = stop_trip(root, ref, 1012, "10:00", end_date="2026-12-02")
    assert t["miles"] == 12 and t["end_date"] == "2026DEC02"


def test_mileage_billing(root):
    save_client(root, "THF", {"prefixes": ["THF"], "mileage_rate": 0.7})
    ref, ident = create_trip(root, {"date": "2026-12-01", "vehicle": "truck",
                                    "start_miles": 1000, "end_miles": 1012,
                                    "client": "THF", "description": "site visit"})
    number = create_bill(root, [ref])
    bill = Timer(root).bill(number)
    assert bill["mileage"] == [ident]
    line = next(l for l in bill["lines"] if l["kind"] == "mileage")
    assert line["miles"] == 12 and line["amount"] == 8.4
    send_bill(root, number)
    assert Timer(root).trip(ref)["status"] == "billed"
    void_bill(root, number)
    assert Timer(root).trip(ref)["status"] == "pending"


def test_mileage_record_route(root):
    app = App(Timer(root))
    with pytest.raises(Redirect):
        app.dispatch("POST", "/mileage/new", {}, Form({
            "date": ["2026-12-01"], "vehicle": ["truck"],
            "start_miles": ["1000"], "end_miles": ["1012"],
            "start_time": ["09:00"], "end_time": ["10:00"],
            "client": ["THF"], "description": ["site visit"], "next": ["/"]}), {})
    assert Timer(root).mileage()[0]["vehicle"] == "truck"
