"""Invoice PDFs, generated on demand from the bill Markdown files."""
from __future__ import annotations

import io
from html import escape
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)

from . import billing

FONTS = Path(__file__).parent / "fonts"
LOGO = Path(__file__).parent / "static" / "brand" / "header.png"
pdfmetrics.registerFont(TTFont("Lexend", str(FONTS / "Lexend-Regular.ttf")))
pdfmetrics.registerFont(TTFont("Lexend-SemiBold", str(FONTS / "Lexend-SemiBold.ttf")))
pdfmetrics.registerFontFamily("Lexend", normal="Lexend", bold="Lexend-SemiBold",
                              italic="Lexend", boldItalic="Lexend-SemiBold")

# Palette from thadhughes.xyz
BROWN = colors.HexColor("#3d2e17")
ORANGE = colors.HexColor("#ff6600")
YELLOW = colors.HexColor("#ffd632")
INK = colors.HexColor("#1a1a1a")
MUTED = colors.HexColor("#6b746b")
LINE = colors.HexColor("#dedede")
WASH = colors.HexColor("#fafafa")

BODY = ParagraphStyle("body", fontName="Lexend", fontSize=9, leading=13, textColor=INK)
SMALL = ParagraphStyle("small", fontName="Lexend", fontSize=8, leading=11, textColor=MUTED)
RIGHT = ParagraphStyle("right", parent=BODY, alignment=TA_RIGHT)
LABEL = ParagraphStyle("label", fontName="Lexend-SemiBold", fontSize=7.5, leading=10,
                       textColor=MUTED)
TITLE = ParagraphStyle("title", fontName="Lexend-SemiBold", fontSize=27, leading=29,
                       textColor=BROWN, alignment=TA_RIGHT)
META = ParagraphStyle("meta", fontName="Lexend-SemiBold", fontSize=9, leading=12,
                      textColor=MUTED, alignment=TA_RIGHT)
SECTION = ParagraphStyle("section", fontName="Lexend-SemiBold", fontSize=9, leading=12,
                         textColor=BROWN, spaceBefore=2, spaceAfter=4)
TH = ParagraphStyle("th", fontName="Lexend-SemiBold", fontSize=8, leading=10,
                    textColor=colors.white)
AMOUNT = ParagraphStyle("amount", fontName="Lexend-SemiBold", fontSize=9, leading=12,
                        textColor=INK, alignment=TA_RIGHT)


def _p(text, style=BODY) -> Paragraph:
    return Paragraph(escape(str(text if text is not None else "")).replace("\n", "<br/>"), style)


def _address(lines: dict, keys: tuple[str, ...]) -> str:
    return "\n".join(str(lines.get(k) or "") for k in keys if lines.get(k))


def render(bill: dict) -> bytes:
    """→ PDF bytes for one bill."""
    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=letter, topMargin=0.65 * inch,
                          bottomMargin=0.65 * inch, leftMargin=0.7 * inch,
                          rightMargin=0.7 * inch,
                          title=f"Invoice {bill.get('number', '')}", author="timr")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body")

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Lexend", 7.5)
        canvas.setFillColor(MUTED)
        who = (bill.get("sender_snapshot") or {}).get("name") or "Hughes Engineering"
        canvas.drawString(doc.leftMargin, 0.42 * inch, f"{who} · design-build-repair")
        canvas.drawRightString(doc.leftMargin + doc.width, 0.42 * inch, f"{bill.get('number', '')} · Page {document.page}")
        canvas.restoreState()

    doc.addPageTemplates([PageTemplate(id="invoice", frames=[frame], onPage=footer)])

    story = []
    logo = Image(str(LOGO), width=2.45 * inch, height=2.45 * inch * 370 / 1111)
    header = Table([[logo, _p("INVOICE", TITLE)]], colWidths=[2.7 * inch, doc.width - 2.7 * inch])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 0),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story += [header, Spacer(1, 4),
              _p(f"{bill.get('number', '')}   ·   {str(bill.get('status', '')).upper()}", META),
              Spacer(1, 10)]
    strip = Table([["", "", ""]], colWidths=[doc.width * 0.4, doc.width * 0.2, doc.width * 0.4],
                  rowHeights=[3])
    strip.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, 0), ORANGE),
                               ("BACKGROUND", (1, 0), (1, 0), YELLOW),
                               ("BACKGROUND", (2, 0), (2, 0), BROWN),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [strip, Spacer(1, 18)]

    sender = bill.get("sender_snapshot") or {}
    client = bill.get("client_snapshot") or {}
    parties = [[_p("FROM", LABEL), _p("BILL TO", LABEL)],
               [_p(sender.get("name", ""), ParagraphStyle("name", parent=BODY,
                                                          fontName="Lexend-SemiBold", fontSize=10)),
                _p(client.get("name", ""), ParagraphStyle("cname", parent=BODY,
                                                          fontName="Lexend-SemiBold", fontSize=10))],
               [_p(_address(sender, ("address",)), BODY), _p(_address(client, ("address",)), BODY)],
               [_p(_address(sender, ("email", "phone", "tax_id")), SMALL),
                _p(_address(client, ("contact", "email", "phone")), SMALL)]]
    t = Table(parties, colWidths=[doc.width / 2, doc.width / 2])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story += [t, Spacer(1, 20)]

    meta = [[_p("Issued", LABEL), _p("Due", LABEL), _p("Terms", LABEL)],
            [_p(bill.get("issued", ""), BODY), _p(bill.get("due", ""), BODY),
             _p(bill.get("terms", ""), BODY)]]
    t = Table(meta, colWidths=[doc.width / 3] * 3)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), WASH),
                           ("BOX", (0, 0), (-1, -1), 0.5, LINE),
                           ("INNERGRID", (0, 0), (-1, -1), 0.5, LINE),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [t, Spacer(1, 22)]

    data = [[_p("Description", TH), _p("Job", TH), _p("Qty / Hours", TH),
             _p("Rate", TH), _p("Amount", TH)]]
    for line in bill.get("lines") or []:
        if not billing.is_visible(line):
            continue
        kind = line.get("kind", "item")
        job = line.get("job", "")
        if kind == "hours":
            desc = line.get("description") or "Hours"
            qty, rate = line.get("hours", 0), line.get("rate", 0)
        elif kind == "mileage":
            desc = line.get("description") or "Mileage"
            qty, rate = line.get("miles", 0), line.get("rate", 0)
        elif kind == "credit":
            desc, qty, rate = line.get("description") or "Credit", "", ""
        else:
            desc = line.get("description", "")
            qty, rate = line.get("qty", 1), line.get("unit_price", 0)
        if kind != "credit" and line.get("markup") and kind != "mileage":
            desc += f" (incl. {line['markup']}% markup)"
        data.append([_p(desc, BODY), _p(job, SMALL),
                     _p(f"{qty:,.2f}" if isinstance(qty, (int, float)) else qty, BODY),
                     _p(billing.money(float(rate)) if isinstance(rate, (int, float)) else rate, BODY),
                     _p(billing.money(billing.line_amount(line)), RIGHT)])
    t = Table(data, colWidths=[doc.width - 3.6 * inch, 1.1 * inch, 0.8 * inch,
                               0.8 * inch, 0.9 * inch], repeatRows=1, hAlign="LEFT")
    style = [("BACKGROUND", (0, 0), (-1, 0), BROWN),
             ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("ALIGN", (1, 1), (1, -1), "LEFT"),
             ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
             ("LINEBELOW", (0, 1), (-1, -2), 0.4, LINE),
             ("TOPPADDING", (0, 0), (-1, -1), 7),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
             ("LEFTPADDING", (0, 0), (-1, -1), 8),
             ("RIGHTPADDING", (0, 0), (-1, -1), 8)]
    for i in range(2, len(data), 2):
        style.append(("BACKGROUND", (0, i), (-1, i), WASH))
    t.setStyle(TableStyle(style))
    story += [t, Spacer(1, 14)]

    totals = billing.bill_totals(bill)
    rows = [[_p("Subtotal", BODY), _p(billing.money(totals["subtotal"]), RIGHT)],
            [_p("Paid", BODY), _p(billing.money(totals["paid"]), RIGHT)],
            [_p("BALANCE DUE", ParagraphStyle("bal", parent=AMOUNT, textColor=colors.white)),
             _p(billing.money(totals["balance"]),
                ParagraphStyle("balamt", parent=AMOUNT, textColor=colors.white))]]
    t = Table(rows, colWidths=[1.25 * inch, 1.15 * inch], hAlign="RIGHT")
    t.setStyle(TableStyle([("BACKGROUND", (0, 2), (-1, 2), BROWN),
                           ("LINEABOVE", (0, 0), (-1, 0), 0.5, LINE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story += [t]

    if bill.get("notes"):
        story += [Spacer(1, 20), _p("Notes", SECTION)]
        box = Table([[_p(bill["notes"], BODY)]], colWidths=[doc.width])
        box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), WASH),
                                 ("BOX", (0, 0), (-1, -1), 0.5, LINE),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 10),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                                 ("TOPPADDING", (0, 0), (-1, -1), 8),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
        story += [box]

    payments = bill.get("payments") or []
    if payments:
        rows = [[_p("Date", LABEL), _p("Method", LABEL), _p("Note", LABEL), _p("Amount", LABEL)]]
        for p in payments:
            rows.append([_p(p.get("date", "")), _p(p.get("method", "")),
                         _p(p.get("note", "")),
                         _p(billing.money(float(p.get("amount") or 0)), RIGHT)])
        t = Table(rows, colWidths=[1.0 * inch, 1.1 * inch, doc.width - 3.1 * inch, 1.0 * inch])
        t.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.5, LINE),
                               ("LINEBELOW", (0, 0), (-1, 0), 0.5, LINE),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 5),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        story += [Spacer(1, 18), _p("Payments", SECTION), t]

    doc.build(story)
    return buf.getvalue()
