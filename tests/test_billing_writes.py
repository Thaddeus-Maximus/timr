from datetime import date

import pytest

from timr import billing
from timr.api import Timer
from timr.writes import add
from timr.writes_billing import (add_payment, create_bill, create_fixed_bid, create_item,
                                 delete_bill, save_client, send_bill, void_bill)
from timr.writes_mileage import create_trip


@pytest.fixture
def client_root(seeded):
    save_client(seeded, "THF", {"name": "THF Inc", "address": "1 Main St", "prefixes": ["THF"],
                                "rate": 100, "terms": "net15", "markup": 10})
    return seeded


def test_create_bill_groups_hours_and_items(client_root):
    item_ref, item_id = create_item(client_root, {"date": "2026-12-01", "description": "Hose reel",
                                                  "client": "THF", "amount": 40, "vendor": "Store"})
    number = create_bill(client_root, ["e1", "e2", item_ref])
    t = Timer(client_root)
    bill = t.bill(number)
    assert bill["status"] == "draft"
    assert bill["entries"] == [1, 2]
    assert bill["items"] == [item_id]
    assert len(bill["lines"]) == 3
    assert all(l["amount"] > 0 for l in bill["lines"])
    send_bill(client_root, number)
    Timer(client_root).refresh()
    assert Timer(client_root).item(item_ref)["status"] == "billed"


def test_bill_status_lifecycle_and_released_entries(client_root):
    number = create_bill(client_root, ["e1"])
    assert Timer(client_root).entry("e1")["billed_by"] == ""
    send_bill(client_root, number)
    assert Timer(client_root).entry("e1")["billed_by"] == number
    assert Timer(client_root).entry("e1")["status"] == "billed"
    add_payment(client_root, number, "2026-12-03", 25.0, "check")
    b = Timer(client_root).bill(number)
    assert b["paid"] == 25.0
    void_bill(client_root, number)
    assert Timer(client_root).entry("e1")["billed_by"] == ""
    assert Timer(client_root).entry("e1")["status"] == "pending"


def test_create_fixed_bid(client_root):
    add(client_root, "Thad", "THF/FIXED-2026", "setup",
        "2026-12-01 09:00", "2026-12-01 10:00")
    trip_ref, trip_id = create_trip(client_root, {"date": "2026-12-01", "vehicle": "truck",
                                                  "start_miles": 1000, "end_miles": 1012,
                                                  "client": "THF", "description": "site"})
    number = create_fixed_bid(client_root, "THF", "THF/FIXED-2026", "Phase 1", 5000,
                              deposit=1000, issued=date(2026, 12, 2), terms="net30")
    bill = Timer(client_root).bill(number)
    assert bill["project"] == "THF/FIXED-2026"
    assert bill["balance"] == 4000
    assert any(l["kind"] == "item" and l["amount"] == 5000 for l in bill["lines"])
    assert any(l["show"] == 0 for l in bill["lines"])


def test_delete_draft_bill(client_root):
    number = create_bill(client_root, ["e1"])
    delete_bill(client_root, number)
    assert Timer(client_root).bill(number) is None


def test_item_status(client_root):
    ref, _ = create_item(client_root, {"date": "2026-12-01", "description": "Materials",
                                       "client": "THF", "amount": 20})
    from timr.writes_billing import set_item_status
    set_item_status(client_root, ref, "ate")
    assert Timer(client_root).item(ref)["status"] == "ate"
