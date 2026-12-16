from datetime import date

from timr import billing, config
from timr.api import Timer
from timr.writes_billing import create_bill, save_client


def test_client_mapping_and_rates(root):
    save_client(root, "THF", {"name": "THF Inc", "prefixes": ["THF"], "rate": 90,
                              "rates": {"SSACT": 110}})
    save_client(root, "SC", {"name": "SC", "prefixes": ["SC"], "rate": 75})
    by_id = {c["id"]: c for c in Timer(root).clients()}
    clients = list(by_id.values())
    assert billing.client_for_job("THF/SSACT", clients)["id"] == "THF"
    assert billing.client_for_job("SC", clients)["id"] == "SC"
    assert billing.client_for_job("UNKNOWN", clients) is None
    assert billing.rate_for(by_id["THF"], "THF/SSACT") == 110
    assert billing.rate_for(by_id["THF"], "THF/RS") == 90
    assert billing.rate_for(by_id["SC"], "HE") == 75
    assert Timer(root).client("THF")["prefixes"] == ["THF"]


def test_terms_and_numbering(root):
    assert billing.terms_days("net15") == 15
    assert billing.terms_days("receipt") == 0
    assert billing.due_date(date(2026, 12, 2), "net30") == date(2027, 1, 1)
    assert config.from_dict({}).invoice_start() == 1


def test_zero_rate_hours_default_hidden(seeded):
    save_client(seeded, "THF", {"prefixes": ["THF"], "rate": 0})
    number = create_bill(seeded, ["e1"])
    bill = Timer(seeded).bill(number)
    assert bill["lines"][0]["show"] == 0
    assert not billing.is_visible(bill["lines"][0])
    assert bill["subtotal"] == 0


def test_line_amounts_and_totals():
    lines = [
        {"kind": "hours", "hours": 2, "rate": 100},
        {"kind": "item", "amount": 40},
        {"kind": "mileage", "miles": 10, "rate": 0.5, "markup": 10},
        {"kind": "credit", "amount": 25},
    ]
    assert [billing.line_amount(l) for l in lines] == [200.0, 40.0, 5.5, -25.0]
    t = billing.bill_totals({"lines": lines, "payments": [{"amount": 150}, {"amount": 50}]})
    assert t == {"subtotal": 220.5, "paid": 200.0, "balance": 20.5}
