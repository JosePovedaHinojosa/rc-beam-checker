"""Detailing checks: bar spacing, crack control, stirrup legs, lap splices and anchorage at the supports."""
from __future__ import annotations

import math
from dataclasses import replace
from typing import Dict, List, Optional

from . import anchorage as anc
from . import development as dev
from . import materials as mat
from . import shear as sh
from .model import BOTTOM, HOOK, STRAIGHT, THROUGH, TOL, TOP, Span
from .results import NG, OK, WARN, Result, at_least, at_most, by_bounds, no_data, where


def worst(rows: List[Result]) -> List[Result]:
    """Keep the governing row. A row without a ratio is kept only if there is no other."""
    rated = [r for r in rows if r.ratio is not None]
    return [max(rated, key=lambda r: r.ratio)] if rated else rows[:1]


def spacing(span: Span) -> List[Result]:
    out: List[Result] = []
    for face in (TOP, BOTTOM):
        rows, wide, unsure = [], [], []
        layers = sorted({b.layer for b in span.bars if b.face == face})
        for a, b in span.intervals():
            x, place = 0.5 * (a + b), f"{face}, {where(a, b)}"
            for layer in layers:
                clear = anc.clear_spacing(span, x, face, layer)
                if clear is None:
                    continue
                biggest = max(bar.db for bar in span.bars_at(x, face) if bar.layer == layer)
                limit = max(25.0, biggest, 4.0 / 3.0 * (span.d_agg or 0.0))
                row = at_least("bar_spacing", "25.2.1", f"{place}, layer {layer}", clear, limit, "mm",
                               "bars spread evenly; inner stirrup legs are not deducted")
                if row.status == NG:
                    best = anc.clear_spacing(span, x, face, layer, stacked=True)
                    if best >= limit * (1.0 - 1e-6):
                        unsure.append(no_data("bar_spacing", "25.2.1", "the bars only fit if the lapped bars are placed "
                                              "one over the other", row.location))
                        continue
                    row = replace(row, capacity=best, ratio=limit / best if best > 0 else math.inf)
                rows.append(row)
            center = anc.center_spacing(span, x, face)
            cc = min((span.bar_y(bar) - bar.db / 2.0 for bar in span.bars_at(x, face) if bar.layer == 1),
                     default=span.cover + span.stirrup_db)
            if center is not None:
                wide.append(at_most("crack_spacing", "24.3.2", place, center, mat.s_max_crack(span.fy, cc), "mm",
                                    "average spacing, with fs = 2/3 fy"))
            elif sum(bar.n for bar in span.bars_at(x, face) if bar.layer == 1) == 1:
                wide.append(at_most("crack_spacing", "24.3.3", place, span.bw, mat.s_max_crack(span.fy, cc), "mm",
                                    "one bar: bw against the spacing limit"))
        governing = worst(rows)
        if governing and governing[0].status == OK and span.d_agg is None:
            governing.append(no_data("bar_spacing", "25.2.1", "d_agg is missing: (4/3) d_agg was not checked", face))
        out += governing + unsure[:1] + worst(wide)
    if any(b.layer > 1 and b.y is None for b in span.bars):
        out.append(at_least("layer_spacing", "25.2.2", "", span.layer_gap, 25.0, "mm"))
    elif any(b.layer > 1 for b in span.bars):
        out += _measured_layers(span)
    if span.fy >= 550.0:
        out.append(no_data("development_grade_550", "25.4.2.2", "bars with fy >= 550 MPa spaced closer than 150 mm need "
                           "Ktr >= 0.5 db; Ktr is not calculated"))
    if span.h > 900.0:
        limit = mat.s_max_crack(span.fy, span.cover + span.stirrup_db)
        out.append(no_data("skin_steel", "9.7.2.3", "h > 900 mm: skin_spacing not given") if span.skin_spacing is None
                   else at_most("skin_steel", "9.7.2.3", "both side faces, h/2 from the tension face", span.skin_spacing,
                                limit, "mm"))
    return out


def _measured_layers(span: Span) -> List[Result]:
    """Clear distance between layers when every position was entered as y."""
    rows = []
    for face in (TOP, BOTTOM):
        for a, b in span.intervals():
            bars = span.bars_at(0.5 * (a + b), face)
            for low in bars:
                for high in bars:
                    if high.layer == low.layer + 1:
                        gap = span.bar_y(high) - high.db / 2.0 - span.bar_y(low) - low.db / 2.0
                        rows.append(at_least("layer_spacing", "25.2.2", f"{face}, {where(a, b)}", max(gap, 0.0), 25.0, "mm"))
    return worst(rows)


def stirrup_legs(span: Span, cap: sh.CapacityShear, zero: Optional[Dict[str, bool]]) -> List[Result]:
    """Distance between legs across the width, and seismic hooks of the stirrups outside 2h."""
    out: List[Result] = []
    for piece in sh.pieces(span):
        z = piece.zone
        if z is None:
            continue
        place = f"{where(piece.start, piece.end)}{', 2h' if piece.hinge else ''}"
        st = sh.piece_strength(span, piece)
        vc = st.vc if zero is None or sh.piece_has_vc(piece, zero) else 0.0
        # with evenly spaced legs, the largest distance is as small as it can be
        given = z.leg_spacing is not None
        value = z.leg_spacing if given else (span.bw - 2.0 * span.cover - z.db) / (z.legs - 1)
        note = "" if given else "smallest possible value, with evenly spaced legs"

        def row(vu: float) -> Result:
            needed = max(0.0, vu / mat.PHI_SHEAR - vc) * 1000.0
            limit, article = mat.s_max_legs(needed, span.fc, span.bw, st.d), "9.7.6.2.2"
            if piece.hinge and span.rules.hoops == "smf" and limit > 350.0:
                limit, article = 350.0, "18.6.4.2"
            return at_most("leg_spacing", article, place, value, limit, "mm", note)

        result = by_bounds(row, *sh.design_bounds(span, cap, piece))
        if not given and result.status != NG:
            result = no_data("leg_spacing", "9.7.6.2.2", "leg_spacing not given", place)
        out.append(result)
    if span.rules.hoops == "smf":
        for z in span.sorted_zones():
            inside = min(span.end_of(z), span.ln - 2.0 * span.h) - max(z.x_start, 2.0 * span.h)
            if inside <= TOL:
                continue
            place = where(z.x_start, span.end_of(z))
            if z.seismic_hooks is None:
                out.append(no_data("seismic_hooks", "18.6.4.5", "seismic_hooks not given", place))
            else:
                out.append(Result("seismic_hooks", "18.6.4.5", OK if z.seismic_hooks else NG, place,
                                  message="" if z.seismic_hooks else "stirrups outside 2h need seismic hooks at both ends"))
    return out


def splices(span: Span) -> List[Result]:
    out: List[Result] = []
    special = span.rules.hoops == "smf"
    for sp in span.splices:
        place = f"{sp.face}, {where(sp.x_start, sp.x_end)}"
        out.append(at_most("splice_bar_size", "25.5.1.1", place, sp.db, dev.MAX_LAP_DB, "mm"))
        ending, starting = anc.splice_bars(span, sp)
        inside = sp.x_start >= -TOL and sp.x_end <= span.ln + TOL
        bars = ending + starting if inside else [b for b in span.bars if (b.face, b.layer) == (sp.face, sp.layer)]
        if not bars or (inside and not (ending and starting)):
            out.append(no_data("splice_length", "25.5.2.1", "a splice goes from the start of one bar to the end of "
                               "the other, and no bars match", place))
        else:
            # every bar as if it had the largest diameter, which covers 25.5.2.2
            same = [replace(b, db=max(b.db, sp.db)) for b in bars]
            need = max(dev.lap_length(anc.straight_length(span, b), sp.class_a) for b in same)
            least = max(dev.lap_length(min(dev.ld_shortest(span, b), dev.ld_table(span, b, math.inf, True)),
                                       sp.class_a) for b in same)
            kind, length = f"Class {'A, as declared' if sp.class_a else 'B'}", sp.x_end - sp.x_start
            row = at_least("splice_length", "25.5.2.1, 25.5.2.2", place, length, need, "mm", kind)
            if row.status == NG:
                row = at_least("splice_length", "25.5.2.1, 25.5.2.2", place, length, least, "mm",
                               f"{kind}; too short even with the largest confinement term of 25.4.2.4")
            if row.status == OK and length < need * (1.0 - 1e-6):
                row = no_data("splice_length", "25.5.2.1, 25.4.2.4", f"{kind}: {length:.0f} mm is less than the "
                              f"{need:.0f} mm for Ktr = 0, but more than the least possible, {least:.0f} mm: calculate Ktr "
                              "and the real bar spacing", place)
            out.append(row)
        if not special:
            continue
        gap = min(sp.x_start, span.ln - sp.x_end)
        if gap < -TOL:
            out.append(Result("splice_location", "18.6.3.3(a)", NG, place, message="the splice enters the joint"))
        else:
            out.append(at_least("splice_location", "18.6.3.3(b)", place, max(gap, 0.0), 2.0 * span.h, "mm", "outside 2h"))
        lo, hi = max(sp.x_start, 0.0), min(sp.x_end, span.ln)
        zones = [z for z in span.sorted_zones() if min(span.end_of(z), hi) - max(z.x_start, lo) > TOL]
        covered = sum(min(span.end_of(z), hi) - max(z.x_start, lo) for z in zones)
        if hi - lo <= TOL:
            continue
        if covered < hi - lo - 2.0 * TOL:
            out.append(Result("splice_hoops", "18.6.3.3", NG, place, message="part of the splice has no stirrups"))
            continue
        d = sh.shear_depth(span, lo, hi)
        out.append(at_most("splice_hoops", "18.6.3.3", place, max(z.s for z in zones), min(d / 4.0, 100.0), "mm"))
        if any(z.closed is False for z in zones):
            out.append(Result("splice_closed_hoops", "18.6.3.3", NG, place, message="hoops are required over the splice"))
        elif any(z.closed is None for z in zones):
            out.append(no_data("splice_closed_hoops", "18.6.3.3", "stirrup type not given", place))
    return out


def anchorage(span: Span, max_bar: Optional[float] = None) -> List[Result]:
    """Bars that end at or pass through each support, and bars longer than the stock length."""
    out: List[Result] = []
    special = span.rules.hoops == "smf"
    for side in ("left", "right"):
        for face in (TOP, BOTTOM):
            place, rows, missing = f"{face}, {side} support", [], set()
            for bar in (b for b in span.bars if b.face == face):
                reaches, kind, embed = anc.bar_end(bar, span, side)
                if not reaches:
                    continue
                tag = f"{place}, {bar.n}x{bar.db:g} mm"
                if kind is None:
                    missing.add("bar ends not given (hook, straight or through); they count in full")
                elif kind != THROUGH and embed is None:
                    missing.add("embedment not given; the bars count in full")
                elif special and kind == THROUGH:
                    rows += _joint_depth(span, side, bar, tag, missing)
                elif special:
                    rows += _ending(span, side, bar, kind, embed, tag, missing)
            for check in sorted({r.check for r in rows}):
                out += worst([r for r in rows if r.check == check])
            for message in sorted(missing):
                out.append(no_data("support_anchorage", "18.8.2" if special else "9.7.3", message, place))
        if span.rules.bottom_quarter:
            out += _bottom_quarter(span, side)
    for bar in span.bars:
        if max_bar and bar.length and bar.length > max_bar:
            out.append(Result("bar_length", "project", WARN, f"{bar.face}, {bar.n}x{bar.db:g} mm", bar.length, max_bar, "mm",
                              message="longer than the stock length: show its splice"))
    return out


def _bottom_quarter(span: Span, side: str) -> List[Result]:
    """18.3.2 and 18.4.2.1: continuous bottom bars, developed for 1.25 fy at the face of the support."""
    areas = [sum(bar.area for bar in span.bars_at(0.5 * (a + b), BOTTOM)) for a, b in span.intervals()]
    limit, article, place = 0.25 * max(areas), span.rules.bottom_quarter, f"{side} face"
    out = [at_least("bottom_quarter", article, "along the span", min(areas), limit, "mm2")] if side == "left" else []
    sure = possible = 0.0
    for bar in (b for b in span.bars if b.face == BOTTOM):
        reaches, kind, embed = anc.bar_end(bar, span, side)
        if not reaches:
            continue
        known = kind == THROUGH or (kind is not None and embed is not None)
        good = kind == THROUGH or (known and embed >= anc.embedment_needed(span, bar, kind, 1.25) - 1e-6)
        sure += bar.area if good else 0.0
        possible += bar.area if good or not known else 0.0
    if sure < limit <= possible:
        out.append(no_data("bottom_anchorage", article, "bar ends not given", place))
    else:
        out.append(at_least("bottom_anchorage", article, place, sure, limit, "mm2", "bottom steel developed for 1.25 fy"))
    return out


def _joint_depth(span, side, bar, place, missing) -> List[Result]:
    c1 = getattr(span, f"c1_{side}")
    if c1 is None:
        missing.add("c1 is needed for the bars that pass through the joint")
        return []
    size = 20.0 / (0.75 if span.lam < 1.0 else 1.0) if mat.is_grade_420(span.fy) else 26.0
    return [at_least("joint_depth_bar", "18.8.2.3", place, c1, size * bar.db, "mm"),
            at_least("joint_depth_beam", "18.8.2.3(c)", place, c1, span.h / 2.0, "mm")]


def _ending(span, side, bar, kind, embed, place, missing) -> List[Result]:
    if bar.db > dev.MAX_JOINT_DB:
        missing.add("18.8.5 covers bars up to No. 36 only")
        return []
    need = anc.embedment_needed(span, bar, kind)
    if kind == HOOK:
        rows = [at_least("support_anchorage", "18.8.5.1", place, embed, need, "mm", "hook in the confined core")]
    else:
        rows = [at_least("support_anchorage", "18.8.5.3", place, embed, need, "mm", "straight bar in the confined core")]
    far = anc.core_distance(span, side)
    if far is None:
        missing.add("c1 and core_cover are needed to check the far face of the core")
        return rows
    # 18.8.2.2: the bar reaches the far face; TOL absorbs rounded input
    rows.append(at_least("far_face_of_core", "18.8.2.2", place, embed + TOL, far, "mm"))
    if kind == STRAIGHT and embed > far + TOL:
        missing.add("a straight bar leaves the core, so it needs the longer length of 18.8.5.4, which is not covered")
    return rows
