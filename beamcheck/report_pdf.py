"""PDF reports with ReportLab: a summary of every span, and a detailed report of selected spans.

The detailed report shows the input, the three figures and every check with its provision, demand, capacity and
ratio, so a span can be audited from the PDF alone.
"""
from __future__ import annotations

import datetime as _dt
import io
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

import matplotlib
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from . import __version__
from . import plots
from .checks import NG, NO_DATA, NOT_COVERED, OK, WARN, SpanReport
from .units import SI, Units


def _fonts():
    try:
        ttf = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        pdfmetrics.registerFont(TTFont("DVSans", str(ttf / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DVSans-Bold", str(ttf / "DejaVuSans-Bold.ttf")))
        pdfmetrics.registerFontFamily("DVSans", normal="DVSans", bold="DVSans-Bold")
        return "DVSans", "DVSans-Bold"
    except Exception:                                          # pragma: no cover
        return "Helvetica", "Helvetica-Bold"


FONT, BOLD = _fonts()
W, H = A4
MARGIN = 15 * mm
INNER = W - 2 * MARGIN
INK, MUTED = colors.HexColor("#1a1a1a"), colors.HexColor("#5f5f5f")
HEAD, ZEBRA, LINE = colors.HexColor("#2d2d2d"), colors.HexColor("#f5f5f5"), colors.HexColor("#cfcfcf")
STATUS_COLOR = {NG: colors.HexColor("#c62828"), NO_DATA: colors.HexColor("#9a6700"), "INCOMPLETE": colors.HexColor("#9a6700"),
                WARN: colors.HexColor("#9a6700"), "ERROR": colors.HexColor("#c62828"), OK: colors.HexColor("#1b7f4b")}

S_TITLE = ParagraphStyle("t", fontName=BOLD, fontSize=14, leading=17, textColor=INK, spaceAfter=3 * mm)
S_H2 = ParagraphStyle("h2", fontName=BOLD, fontSize=10, leading=13, textColor=INK, spaceBefore=4 * mm, spaceAfter=2 * mm)
S_BODY = ParagraphStyle("b", fontName=FONT, fontSize=8, leading=10.5, textColor=INK)
S_SMALL = ParagraphStyle("s", fontName=FONT, fontSize=6.8, leading=8.5, textColor=MUTED)
S_CELL = ParagraphStyle("c", fontName=FONT, fontSize=7, leading=8.6, textColor=INK)
S_HEAD = ParagraphStyle("hc", fontName=BOLD, fontSize=7, leading=8.6, textColor=colors.white)

DISCLAIMER = ("This report supports an engineering review. It does not replace the judgment of the engineer of record. "
              "Check the input, the assumptions and the list of what is not checked.")


def _p(text: object, style=S_CELL) -> Paragraph:
    safe = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return Paragraph(safe, style)


def _num(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return ""
    if value == float("inf"):
        return "inf"
    return f"{value:.{digits}f}" if abs(value) >= 1 or value == 0 else f"{value:.3g}"


def _table(head: Sequence[str], rows: List[list], widths: Sequence[float], status_col: Optional[int] = None) -> Table:
    data = [[_p(h, S_HEAD) for h in head]] + [[c if isinstance(c, Paragraph) else _p(c) for c in r] for r in rows]
    t = Table(data, colWidths=list(widths), repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), HEAD), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE), ("TOPPADDING", (0, 0), (-1, -1), 1.6),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6), ("LEFTPADDING", (0, 0), (-1, -1), 2.5),
             ("RIGHTPADDING", (0, 0), (-1, -1), 2.5)]
    for i in range(1, len(data)):
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (-1, i), ZEBRA))
    if status_col is not None:
        for i, r in enumerate(rows, start=1):
            status = r[status_col] if isinstance(r[status_col], str) else ""
            if status in STATUS_COLOR and status != OK:
                data[i][status_col] = Paragraph(status, ParagraphStyle("st", parent=S_CELL, fontName=BOLD,
                                                                       textColor=STATUS_COLOR[status]))
    t.setStyle(TableStyle(style))
    return t


def _page(canvas, doc, label: str) -> None:
    canvas.saveState()
    canvas.setFont(FONT, 7)
    canvas.setFillColor(MUTED)
    canvas.drawString(MARGIN, 9 * mm, f"rc-beam-checker {__version__} · ACI 318-25 · {label}")
    canvas.drawRightString(W - MARGIN, 9 * mm, f"Page {doc.page}")
    canvas.restoreState()


def _build(story: list, label: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=label, author="rc-beam-checker")
    doc.build(story, onFirstPage=lambda c, d: _page(c, d, label), onLaterPages=lambda c, d: _page(c, d, label))
    return buf.getvalue()


def _meta(meta: Optional[Dict[str, str]], units: Units) -> List[list]:
    rows = [["Date", _dt.date.today().isoformat()], ["Units", "SI (mm, MPa, kN)" if units is SI else units.name]]
    return rows + [[k, v] for k, v in (meta or {}).items()]


# ----------------------------------------------------------------------------------------------------- summary
def summary(reports: Sequence[SpanReport], errors: Dict[str, str], units: Units = SI,
            meta: Optional[Dict[str, str]] = None) -> bytes:
    states = Counter(r.status for r in reports)
    story: list = [Paragraph("RC beam checks: summary", S_TITLE), Paragraph(DISCLAIMER, S_SMALL), Spacer(1, 3 * mm),
                   _table(["Item", "Value"], _meta(meta, units), [40 * mm, INNER - 40 * mm])]
    story += [Paragraph("Result", S_H2),
              _table(["Spans", "OK", "NG", "Incomplete", "Error"],
                     [[len(reports) + len(errors), states.get(OK, 0), states.get(NG, 0), states.get("INCOMPLETE", 0),
                       len(errors)]], [INNER / 5] * 5)]
    failing = Counter(c for r in reports for c in {x.check for x in r.results if x.status == NG})
    if failing:
        story += [Paragraph("Spans that do not comply, by check", S_H2),
                  _table(["Check", "Spans NG"], [[k, v] for k, v in failing.most_common()], [70 * mm, 30 * mm])]
    rows = []
    for r in reports:
        gov, shear = r.governing, r.worst("shear_capacity")
        rows.append([r.span.id, r.span.level, r.span.axis, r.span.frame_type.upper(), r.status, gov.check if gov else "",
                     gov.article if gov else "", _num(gov.ratio) if gov else "", _num(shear.ratio) if shear else ""])
    rows += [[sid, "", "", "", "ERROR", msg, "", "", ""] for sid, msg in errors.items()]
    story += [Paragraph("Spans", S_H2),
              _table(["Span", "Level", "Axis", "Frame", "Status", "Governing check", "Article", "Ratio", "Shear D/C"],
                     rows, [27 * mm, 14 * mm, 12 * mm, 13 * mm, 20 * mm, 38 * mm, 22 * mm, 13 * mm, 15 * mm], status_col=4)]
    story += [Paragraph("Not checked in this version", S_H2), Paragraph("; ".join(NOT_COVERED) + ".", S_BODY)]
    return _build(story, "Summary")


# ---------------------------------------------------------------------------------------------------- detailed
def _png(fig, width: float) -> Image:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160)
    w, h = fig.get_size_inches()
    buf.seek(0)
    return Image(buf, width=width, height=width * h / w)


def _inputs(rep: SpanReport, units: Units) -> List[list]:
    s, cap = rep.span, rep.capacity
    f = lambda v, u: "" if v is None else f"{_num(units.output(v, u)[0])} {units.output(v, u)[1]}"
    rows = [["Section and span", f"bw × h = {f(s.bw, 'mm')} × {f(s.h, 'mm')}, ln = {f(s.ln, 'mm')}, cover {f(s.cover, 'mm')}"],
            ["Materials", f"f'c = {f(s.fc, 'MPa')}, fy = {f(s.fy, 'MPa')}, fyt = {f(s.fyt, 'MPa')}, λ = {s.lam:g}"],
            ["Frame type", s.frame_type.upper()],
            ["Supports (c1, c2)", f"left {f(s.c1_left, 'mm') or '-'} × {f(s.c2_left, 'mm') or '-'}; "
                                  f"right {f(s.c1_right, 'mm') or '-'} × {f(s.c2_right, 'mm') or '-'}"],
            ["Gravity", cap.gravity_note],
            ["End moments for Ve", ", ".join(f"{k.replace('_', ' ')} {f(v, 'kN.m')}" for k, v in cap.mpr.items())],
            ["Vp by sway", f"L {f(cap.vp['L'], 'kN')}, R {f(cap.vp['R'], 'kN')}"]]
    if cap.gravity is not None:
        rows.append(["Ve at the faces", f"left {f(cap.ve['left'], 'kN')}, right {f(cap.ve['right'], 'kN')}"])
    if rep.vc_zero is not None:
        rows.append(["Vc = 0 within 2h (18.6.5.2)", f"left {'yes' if rep.vc_zero['left'] else 'no'}, "
                                                     f"right {'yes' if rep.vc_zero['right'] else 'no'}"])
    rows.append(["Options", f"slab steel in Mpr: {'yes' if rep.options.include_slab else 'no'}; compression steel: "
                            f"{'yes' if rep.options.compression_steel else 'no'}"])
    return rows


def detailed(reports: Iterable[SpanReport], units: Units = SI, meta: Optional[Dict[str, str]] = None) -> bytes:
    story: list = []
    for k, rep in enumerate(reports):
        if k:
            story.append(PageBreak())
        s = rep.span
        story += [Paragraph(plots.title_of(s), S_TITLE),
                  Paragraph(f"Status: <b>{rep.status}</b> · {rep.count(NG)} NG · {rep.count(NO_DATA)} without data · "
                            f"{rep.count(WARN)} warnings", S_BODY), Spacer(1, 2 * mm),
                  _table(["Input", "Value"], _inputs(rep, units), [42 * mm, INNER - 42 * mm])]
        story += [Spacer(1, 3 * mm), _png(plots.elevation(s), INNER), _png(plots.shear(rep, units), INNER),
                  _png(plots.flexure(rep, units), INNER)]
        rows = []
        for r in rep.results:
            d, u = units.output(r.demand, r.unit)
            c, _ = units.output(r.capacity, r.unit)
            rows.append([r.check.replace("_", " "), r.article, r.location, r.status, _num(d), _num(c), u, _num(r.ratio),
                         _p(r.message, S_SMALL)])
        story += [KeepTogether([Paragraph("Checks", S_H2)]),
                  _table(["Check", "Article", "Location", "Status", "Demand", "Capacity", "Unit", "Ratio", "Note"], rows,
                         [23 * mm, 16 * mm, 25 * mm, 12 * mm, 15 * mm, 15 * mm, 12 * mm, 11 * mm, INNER - 129 * mm],
                         status_col=3)]
        story += [Spacer(1, 2 * mm), Paragraph("A ratio above 1 never complies. Demand and capacity are swapped for "
                                               "minimum limits, so the ratio still fails above 1.", S_SMALL)]
    if not story:
        story = [Paragraph("No spans selected.", S_BODY)]
    story += [Paragraph("Not checked in this version", S_H2), Paragraph("; ".join(NOT_COVERED) + ".", S_BODY),
              Spacer(1, 2 * mm), Paragraph(DISCLAIMER, S_SMALL)]
    return _build(story, "Span report")
