"""Figures of one span: elevation, shear along the span and flexural strength along the span.

They use matplotlib's object interface (no pyplot), so they are safe in the app and in batch PDF reports.
Lengths along the span are always in m; forces and moments follow the chosen units.
"""
from __future__ import annotations

from typing import List

from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from . import shear as sh
from .anchorage import sample_points
from .checks import SpanReport
from .flexure import strength_at
from .model import BOTTOM, HOOK, STRAIGHT, THROUGH, TOP, Span
from .units import SI, Units

INK, MUTED, GRID = "#1f1f1f", "#6b6b6b", "#d9d9d9"
TOP_C, BOT_C = "#2a78d6", "#c2410c"            # bars of each face
DEMAND_C, CAP_C, NG_C, ZONE_C = "#1f1f1f", "#1baf7a", "#d03b3b", "#2a78d6"


def _frame(fig: Figure, title: str):
    ax = fig.add_subplot(1, 1, 1)
    ax.set_title(title, fontsize=10, loc="left", color=INK)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(labelsize=8, colors=MUTED)
    ax.grid(True, color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    return ax


def _hinges(ax, span: Span, ymin: float, ymax: float) -> None:
    """Shade the 2h regions where they apply."""
    if not (span.rules.hoops or span.rules.vc_rule):
        return
    two_h = min(2.0 * span.h, span.ln / 2.0) / 1000.0
    for x0 in (0.0, span.ln / 1000.0 - two_h):
        ax.add_patch(Rectangle((x0, ymin), two_h, ymax - ymin, fc=ZONE_C, alpha=0.07, lw=0, zorder=0))


def title_of(span: Span) -> str:
    where = " ".join(t for t in (span.level, span.axis) if t)
    return f"{span.id}{' · ' + where if where else ''} · {span.bw:g}×{span.h:g} mm · ln = {span.ln / 1000:.2f} m · {span.frame_type.upper()}"


# --------------------------------------------------------------------------------------------------- elevation
def elevation(span: Span) -> Figure:
    """Bars with their extent and ends, stirrup zones, lap splices and the 2h regions. Vertical scale exaggerated."""
    fig = Figure(figsize=(10, 4.2), dpi=110)
    ax = fig.add_subplot(1, 1, 1)
    ax.set_title("Elevation (vertical scale exaggerated)", fontsize=10, loc="left", color=INK)
    L, H = span.ln / 1000.0, span.h / 1000.0
    c_left = (span.c1_left or 0.25 * span.h) / 1000.0
    c_right = (span.c1_right or 0.25 * span.h) / 1000.0
    zone_band = 0.45 * H
    ax.set_xlim(-c_left - 0.08 * L - 0.15, L + c_right + 0.15)
    ax.set_ylim(-zone_band - 0.45 * H, 1.45 * H)
    ax.axis("off")
    _hinges(ax, span, 0.0, H)
    # beam and supports
    ax.add_patch(Rectangle((0, 0), L, H, fc="none", ec=INK, lw=1.2, zorder=2))
    for x0, w, known in ((-c_left, c_left, span.c1_left), (L, c_right, span.c1_right)):
        ax.add_patch(Rectangle((x0, -0.3 * H), w, 1.6 * H, fc="#eeeeee", ec=MUTED, lw=0.8,
                               ls="-" if known else "--", hatch="///" if known else None, zorder=1))
    # bars
    labels: List[tuple] = []
    for k, bar in enumerate(span.bars):
        top = bar.face == TOP
        y = (span.h - span.bar_y(bar) if top else span.bar_y(bar)) / 1000.0
        x0, x1 = bar.x_start / 1000.0, span.end_of(bar) / 1000.0
        color, lw = (TOP_C if top else BOT_C), 0.6 + bar.db / 10.0
        ax.plot([x0, x1], [y, y], color=color, lw=lw, solid_capstyle="butt", zorder=4)
        for side, at, kind, embed in (("left", x0, bar.start, bar.embed_start), ("right", x1, bar.end, bar.embed_end)):
            at_support = (at <= 1e-3) if side == "left" else (at >= L - 1e-3)
            sign = -1 if side == "left" else 1
            if not at_support:
                ax.plot([at], [y], marker="o", ms=2.5, color=color, zorder=5)
                continue
            col = c_left if side == "left" else c_right
            if kind == THROUGH:
                reach = col
            elif kind in (HOOK, STRAIGHT):
                reach = (embed or 0.0) / 1000.0
            else:
                ax.text(at + sign * 0.03, y, "?", fontsize=7, color=NG_C, ha="center", va="center", zorder=6)
                continue
            ax.plot([at, at + sign * reach], [y, y], color=color, lw=lw, solid_capstyle="butt", zorder=4)
            if kind == HOOK:
                tail = 0.18 * H * (-1 if top else 1)
                ax.plot([at + sign * reach] * 2, [y, y + tail], color=color, lw=lw, zorder=4)
        labels.append((x0, x1, y, top, f"{bar.n}Ø{bar.db:g}" + (f" L{bar.layer}" if bar.layer > 1 else "")))
    # bar labels above the beam (top bars) and below it (bottom bars), staggered so they do not overlap
    for top in (True, False):
        rows: List[List[tuple]] = []
        for x0, x1, _, t, text in sorted((q for q in labels if q[3] == top), key=lambda q: q[0]):
            mid = 0.5 * (x0 + x1)
            row = next((r for r in rows if all(abs(mid - m) > 0.09 * L for m, _ in r)), None)
            if row is None:
                rows.append(row := [])
            row.append((mid, text))
        for i, row in enumerate(rows[:4]):
            y = H * (1.08 + 0.1 * i) if top else -H * (0.08 + 0.1 * i)
            for mid, text in row:
                ax.text(mid, y, text, fontsize=7, ha="center", va="center", color=TOP_C if top else BOT_C)
    # lap splices
    for sp in span.splices:
        y = (span.h - span.cover - span.stirrup_db) / 1000.0 if sp.face == TOP else (span.cover + span.stirrup_db) / 1000.0
        ax.annotate("", xy=(sp.x_start / 1000.0, y), xytext=(sp.x_end / 1000.0, y),
                    arrowprops=dict(arrowstyle="|-|", color=INK, lw=0.8, shrinkA=0, shrinkB=0), zorder=6)
        ax.text(0.5 * (sp.x_start + sp.x_end) / 1000.0, y + (-0.07 if sp.face == TOP else 0.07) * H, "lap",
                fontsize=6.5, ha="center", va="center", color=INK, zorder=6)
    # stirrup zones, in a band below the beam
    yb = -0.5 * H
    zones = span.sorted_zones()
    covered = []
    for z in zones:
        x0, x1 = max(z.x_start, 0.0) / 1000.0, span.end_of(z) / 1000.0
        covered.append((x0, x1))
        ax.add_patch(Rectangle((x0, yb - 0.08 * H), x1 - x0, 0.16 * H, fc="#e8f0fb" if z.closed else "#f4f4f4",
                               ec=MUTED, lw=0.6, zorder=2))
        text = f"{z.legs}×Ø{z.db:g} @{z.s:g}" + (" hoops" if z.closed else "")
        ax.text(0.5 * (x0 + x1), yb, text, fontsize=6.5, ha="center", va="center", color=INK, zorder=3)
    cursor = 0.0
    for x0, x1 in sorted(covered) + [(L, L)]:
        if x0 - cursor > 1e-3:
            ax.add_patch(Rectangle((cursor, yb - 0.08 * H), x0 - cursor, 0.16 * H, fc="none", ec=NG_C, lw=0.8,
                                   hatch="xx", zorder=2))
        cursor = max(cursor, x1)
    ax.text(-c_left - 0.05, yb, "Stirrups", fontsize=7, ha="right", va="center", color=MUTED)
    ax.text(0.0, yb - 0.14 * H, "x = 0 (left face)", fontsize=6.5, ha="left", va="top", color=MUTED)
    ax.text(L, yb - 0.14 * H, f"x = {L:.2f} m", fontsize=6.5, ha="right", va="top", color=MUTED)
    fig.subplots_adjust(left=0.02, right=0.98, top=0.9, bottom=0.03)
    return fig


# ------------------------------------------------------------------------------------------------------- shear
def shear(report: SpanReport, units: Units = SI) -> Figure:
    """Design shear against phi Vn in every piece. Pieces where the demand exceeds phi Vn are shaded."""
    span, cap = report.span, report.capacity
    fig = Figure(figsize=(10, 3.6), dpi=110)
    ax = _frame(fig, "Shear along the span")
    f = lambda v: units.output(v, "kN")[0]
    unit = units.output(1.0, "kN")[1]
    L = span.ln / 1000.0
    top = 0.0
    pieces = sh.pieces(span)
    capacity = []
    for p in pieces:
        phi_vn = sh.design_strength(span, p, report.vc_zero)[0]
        capacity.append((p, phi_vn))
        ax.plot([p.start / 1000.0, p.end / 1000.0], [f(phi_vn)] * 2, color=CAP_C, lw=2, solid_capstyle="butt", zorder=4)
        top = max(top, f(phi_vn))
    ax.plot([], [], color=CAP_C, lw=2, label="φVn of each stirrup zone")
    if span.rules.capacity and cap.gravity is not None:
        xs = sorted({i * span.ln / 300.0 for i in range(301)} | {p.start for p in pieces} | {p.end for p in pieces})
        env = [cap.demand(x, -1 if x > 0 else 1)[0] for x in xs]
        sway_l = [cap.gravity.at(x) + cap.vp["L"] for x in xs]
        sway_r = [cap.gravity.at(x) - cap.vp["R"] for x in xs]
        label = "Ve from Mpr" if span.rules.capacity == "mpr" else "Ve from Mn"
        ax.plot([x / 1000.0 for x in xs], [f(abs(v)) for v in sway_l], color=MUTED, lw=0.8, ls="--", label="sway L")
        ax.plot([x / 1000.0 for x in xs], [f(abs(v)) for v in sway_r], color=MUTED, lw=0.8, ls=":", label="sway R")
        ax.plot([x / 1000.0 for x in xs], [f(v) for v in env], color=DEMAND_C, lw=1.6, label=f"|{label}| + Vg")
        top = max(top, max(f(v) for v in env))
        for p, phi_vn in capacity:
            seg = [(x, v) for x, v in zip(xs, env) if p.start <= x <= p.end]
            if any(v > phi_vn * (1 + 1e-6) for _, v in seg):
                ax.fill_between([x / 1000.0 for x, _ in seg], [f(phi_vn)] * len(seg), [f(max(v, phi_vn)) for _, v in seg],
                                color=NG_C, alpha=0.25, lw=0, zorder=3)
    elif span.rules.capacity:
        ax.text(0.5, 0.92, cap.gravity_note, transform=ax.transAxes, ha="center", fontsize=8, color=NG_C)
    for name, marker, label in (("vu", "o", "Vu from analysis"), ("vu_2e", "^", "Vu with E doubled")):
        pts = [(d.x / 1000.0, f(abs(getattr(d, name)))) for d in span.demands if getattr(d, name) is not None]
        if pts:
            ax.plot(*zip(*pts), ls="none", marker=marker, ms=3.5, color=INK, mfc="white", label=label, zorder=5)
            top = max(top, max(v for _, v in pts))
    _hinges(ax, span, 0.0, 1.15 * top or 1.0)
    ax.set_xlim(0, L)
    ax.set_ylim(0, 1.15 * top or 1.0)
    ax.set_xlabel("x from the left face (m)", fontsize=8, color=MUTED)
    ax.set_ylabel(f"Shear ({unit})", fontsize=8, color=MUTED)
    ax.legend(fontsize=7, frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.2))
    fig.subplots_adjust(left=0.08, right=0.98, top=0.88, bottom=0.3)
    return fig


# ----------------------------------------------------------------------------------------------------- flexure
def flexure(report: SpanReport, units: Units = SI) -> Figure:
    """phi Mn with the developed steel (positive up, negative down) and the factored moments from analysis."""
    span, opts = report.span, report.options
    fig = Figure(figsize=(10, 3.8), dpi=110)
    ax = _frame(fig, "Flexural strength along the span (positive moment up)")
    f = lambda v: units.output(v, "kN.m")[0]
    unit = units.output(1.0, "kN.m")[1]
    xs = sorted({i * span.ln / 200.0 for i in range(201)} | set(sample_points(span)))
    curves = {}
    for face, sign in ((BOTTOM, 1.0), (TOP, -1.0)):
        for shifted in (False, True):
            vals = []
            for x in xs:
                bars = span.bars_at(x, face)
                vals.append(sign * f(strength_at(span, x, face, compression_steel=opts.compression_steel,
                                                 developed=True, shifted=shifted).phi_mn) if bars else 0.0)
            curves[(face, shifted)] = vals
    m = [x / 1000.0 for x in xs]
    ax.plot(m, curves[(BOTTOM, False)], color=BOT_C, lw=1.6, label="φMn+ (developed steel)")
    ax.plot(m, curves[(TOP, False)], color=TOP_C, lw=1.6, label="−φMn− (developed steel)")
    ax.plot(m, curves[(BOTTOM, True)], color=BOT_C, lw=0.9, ls="--", label="counted against Mu (9.7.3.3)")
    ax.plot(m, curves[(TOP, True)], color=TOP_C, lw=0.9, ls="--")
    pos = [(d.x / 1000.0, f(d.mu_pos)) for d in span.demands if d.mu_pos is not None]
    neg = [(d.x / 1000.0, -f(d.mu_neg)) for d in span.demands if d.mu_neg is not None]
    if pos:
        ax.plot(*zip(*pos), ls="none", marker="o", ms=3.5, color=INK, mfc="white", label="Mu from analysis")
    if neg:
        ax.plot(*zip(*neg), ls="none", marker="o", ms=3.5, color=INK, mfc="white")
    ax.axhline(0, color=INK, lw=0.8)
    lo = min(min(curves[(TOP, False)]), min((v for _, v in neg), default=0.0))
    hi = max(max(curves[(BOTTOM, False)]), max((v for _, v in pos), default=0.0))
    _hinges(ax, span, 1.1 * lo, 1.1 * hi)
    ax.set_xlim(0, span.ln / 1000.0)
    ax.set_ylim(1.1 * lo, 1.1 * hi)
    ax.set_xlabel("x from the left face (m)", fontsize=8, color=MUTED)
    ax.set_ylabel(f"Moment ({unit})", fontsize=8, color=MUTED)
    ax.legend(fontsize=7, frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.2))
    fig.subplots_adjust(left=0.08, right=0.98, top=0.88, bottom=0.3)
    return fig
