from datetime import date

from timr import billing, config
from timr.api import Timer
from timr.writes_billing import create_bill, save_client


def test_client_mapping_and_rates(root):
    save_client(root, "THF", {"name": "THF Inc", "prefixes": ["THF"], "rate": 90,
                              "rates": {"SSACT": 110}})
    save_client(root, "SC", {"name": "SC", "prefixes": ["SC"], "rate": 75})
    clients = [billing.load_client(root, n) for n in ("THF", "SC")]
    assert billing.client_for_job("THF/SSACT", clients)["id"] == "THF"
    assert billing.client_for_job("SC", clients)["id"] == "SC"
    assert billing.client_for_job("UNKNOWN", clients) is None
    assert billing.rate_for(clients[0], "THF/SSACT") == 110
    assert billing.rate_for(clients[0], "THF/RS") == 90
    assert billing.rate_for(clients[1], "HE") == 75
    indexed = {c["id"]: c for c in Timer(root).clients()}
    assert indexed["THF"]["prefixes"] == ["THF"]
    assert indexed["SC"]["prefixes"] == ["SC"]


def test_terms_and_numbering(root):
    assert billing.terms_days("net15") == 15
    assert billing.terms_days("receipt") == 0
    assert billing.due_date(date(2026, 12, 2), "net30") == date(2027, 1, 1)
    assert billing.next_number(root) == "INV-0001"
    billing.save_bill(root, "INV-0004", {"number": "INV-0004"})
    assert billing.next_number(root) == "INV-0005"

    custom = config.from_dict({"invoice_format": "HE-{year}-{short_year}-{seq:03d}",
                               "invoice_start": 10})
    assert billing.next_number(root, custom).startswith(f"HE-{date.today().year}-")
    assert billing.next_number(root, custom).endswith("-010")
    assert config.from_dict({}).invoice_start() == 1


def test_zero_rate_hours_default_hidden(seeded):
    save_client(seeded, "THF", {"name": "THF", "prefixes": ["THF"], "rate": 0})
    number = create_bill(seeded, ["Thad.md:1"])
    bill = billing.load_bill(seeded, number)
    assert bill["lines"][0]["show"] is False
    assert not billing.is_visible(bill["lines"][0])
    assert billing.bill_totals(bill)["subtotal"] == 0


def test_line_amounts_and_totals(root):
    lines = [
        {"kind": "hours", "hours": 2, "rate": 100},
        {"kind": "item", "amount": 40},
        {"kind": "mileage", "miles": 10, "rate": 0.5, "markup": 10},
        {"kind": "credit", "amount": 25},
    ]
    assert [billing.line_amount(l) for l in lines] == [200.0, 40.0, 5.5, -25.0]
    bill = {"lines": lines, "payments": [{"amount": 150}, {"amount": 50}]}
    t = billing.bill_totals(bill)
    assert t == {"subtotal": 220.5, "paid": 200.0, "balance": 20.5}
