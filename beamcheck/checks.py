"""All checks of one span. Every result names its provision, demand, capacity and status."""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional

from . import detailing
from . import materials as mat
from . import shear as sh
from .anchorage import sample_points
from .flexure import effective_depth, strength_at
from .model import BOTTOM, TOL, TOP, Span
from .results import (INCOMPLETE, NG, NO_DATA, OK, WARN, Result, at_least, at_most, by_bounds,  # noqa: F401
                      no_data, where)

NOT_COVERED = (
    "lateral support of alternate bars (25.7.2.3)", "bar cut-offs in tension zones (9.7.3.5) and 9.7.3.8",
    "structural integrity (9.7.7)", "mechanical and welded splices", "hook dimensions (25.3)",
    "straight bars outside the joint core (18.8.5.4)", "concentrated loads within 2h (9.9.1.1(b))",
    "beams with high axial load", "torsion", "deflection",
)


@dataclass
class Options:
    include_slab: bool = False         # slab steel in Mpr; off by default
    compression_steel: bool = True
    max_bar_length: Optional[float] = None    # stock length, mm


@dataclass
class SpanReport:
    span: Span
    options: Options
    capacity: sh.CapacityShear
    vc_zero: Optional[Dict[str, bool]]
    results: List[Result] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(r.status == status for r in self.results)

    @property
    def status(self) -> str:
        """NG wins. Without any NG, a missing input makes the span INCOMPLETE, never OK."""
        if self.count(NG):
            return NG
        return INCOMPLETE if self.count(NO_DATA) else OK

    @property
    def governing(self) -> Optional[Result]:
        rated = [r for r in self.results if r.ratio is not None and r.status != WARN]
        return max(rated, key=lambda r: r.ratio, default=None)

    def worst(self, check: str) -> Optional[Result]:
        rated = [r for r in self.results if r.check == check and r.ratio is not None]
        return max(rated, key=lambda r: r.ratio, default=None)


def check_span(span: Span, options: Optional[Options] = None) -> SpanReport:
    options = options or Options()
    cap = sh.capacity_shear(span, options.include_slab, options.compression_steel)
    zero = sh.vc_is_zero(span, cap) if cap.gravity else None
    report = SpanReport(span, options, cap, zero)
    out = report.results
    out += _materials(span)
    out += _geometry(span)
    out += _longitudinal(span, options)
    out += _flexure_demands(span, options)
    out += _capacity_shear(span, cap, zero, options)
    out += _analysis_shear(span)
    out += _transverse(span, cap, zero)
    out += detailing.spacing(span)
    out += detailing.stirrup_legs(span, cap, zero)
    out += detailing.splices(span)
    out += detailing.anchorage(span, options.max_bar_length)
    return report


# -------------------------------------------------------------------- materials and geometry
def _materials(span: Span) -> List[Result]:
    return [
        at_least("fc_min", "19.2.1.1", "", span.fc,
                 mat.FC_MIN_SMF if span.rules.special_materials else mat.FC_MIN, "MPa"),
        at_most("fy_max", "20.2.2.4(a)", "", span.fy, span.rules.fy_max, "MPa"),
        at_most("fyt_max", "20.2.2.4(a)", "", span.fyt, span.rules.fyt_max, "MPa"),
    ]


def _smf_geometry(span: Span) -> List[Result]:
    d = max(effective_depth(span, x, face) for x in (0.0, span.ln) for face in (TOP, BOTTOM) if span.bars_at(x, face))
    out = [
        at_least("clear_span", "18.6.2.1(a)", "", span.ln, 4.0 * d, "mm", "ln >= 4d, with the largest d at the faces"),
        at_least("width", "18.6.2.1(b)", "", span.bw, max(0.3 * span.h, 250.0), "mm"),
    ]
    for side in ("left", "right"):
        overhang = getattr(span, f"overhang_{side}")
        c1, c2 = getattr(span, f"c1_{side}"), getattr(span, f"c2_{side}")
        if overhang == 0:
            out.append(Result("overhang", "18.6.2.1(c)", OK, f"{side} support", 0.0, message="the beam does not project"))
        elif None in (overhang, c1, c2):
            out.append(no_data("overhang", "18.6.2.1(c)", "needs overhang, c1 and c2", f"{side} support"))
        else:
            out.append(at_most("overhang", "18.6.2.1(c)", f"{side} support", overhang, min(c2, 0.7 * c1), "mm"))
    return out


def _geometry(span: Span) -> List[Result]:
    out = _smf_geometry(span) if span.rules.hoops == "smf" else []
    if span.ln <= 4.0 * span.h:
        out.append(Result("deep_beam", "9.9.1.1(a)", WARN, "", span.ln, 4.0 * span.h, "mm",
                          message="ln <= 4h: if struts can form between loads and supports, it is a deep beam (9.9)"))
    if span.rules.axial_article and (span.pu or 0.0) * 1000.0 > span.bw * span.h * span.fc / 10.0:
        out.append(no_data("axial_hoops", span.rules.axial_article,
                           "Pu > Ag f'c/10 needs other transverse reinforcement; not covered yet"))
    return out


# -------------------------------------------------------------------- longitudinal reinforcement
def _longitudinal(span: Span, options: Options) -> List[Result]:
    out: List[Result] = []
    rules = span.rules
    stretches = [(a, b, 0.5 * (a + b)) for a, b in span.intervals()]
    for face in (TOP, BOTTOM):
        counts = [(sum(b.n for b in span.bars_at(x, face)), a, b) for a, b, x in stretches]
        n, a, b = min(counts, key=lambda item: item[0])
        out.append(at_least("two_continuous_bars", rules.bars_article, f"{face}, {where(a, b)}", n, 2, "bars"))
        low, high, tension = [], [], []
        for a, b, x in stretches:
            bars = span.bars_at(x, face)
            place = f"{face}, {where(a, b)}"
            if not bars:
                low.append(at_least("as_min", "9.6.1.2", place, 0.0, mat.as_min(span.fc, span.fy, span.bw, span.h), "mm2",
                                    "no bars; the limit uses h instead of d"))
                continue
            strength = strength_at(span, x, face, compression_steel=options.compression_steel)
            area, d = sum(bar.area for bar in bars), effective_depth(span, x, face)
            low.append(at_least("as_min", "9.6.1.2", place, area, mat.as_min(span.fc, span.fy, span.bw, d), "mm2"))
            if rules.every_section:
                high.append(at_most("rho_max", "18.6.3.1", place, area / (span.bw * d), mat.rho_max_smf(span.fy), "-"))
            tension.append(at_least("tension_controlled", "9.3.3.1", place, strength.eps_t,
                                    mat.yield_strain(span.fy) + 0.003, "-"))
        lowest = max(low, key=lambda r: r.ratio)
        if not rules.every_section and lowest.status == NG:
            lowest = _as_min_where_needed(span, face, options)
        out.append(lowest)
        for group in (high, tension):
            if group:
                out.append(max(group, key=lambda r: r.ratio))
    if rules.face_fraction:
        out += _strength_along_span(span, options)
    return out


def _as_min_where_needed(span: Span, face: str, options: Options) -> Result:
    """9.6.1.1 and 9.6.1.3 for IMF and OMF, when some section has less than the minimum.

    The minimum applies where analysis needs tension steel, unless the steel is 4/3 of what analysis needs, taken
    here as As Mu / phi Mn. The given sections can prove that it fails, but not that the others comply.
    """
    name = "mu_pos" if face == BOTTOM else "mu_neg"
    rows = []
    for dem in span.demands:
        mu = abs(getattr(dem, name) or 0.0)
        for x in (min(max(dem.x + dx, 0.0), span.ln) for dx in (-2 * TOL, 2 * TOL)):
            if mu == 0.0:
                continue
            bars, place = span.bars_at(x, face), f"{face}, x = {dem.x:.0f} mm"
            if not bars:
                rows.append(at_least("as_min", "9.6.1.1", place, 0.0, mat.as_min(span.fc, span.fy, span.bw, span.h), "mm2",
                                     "no bars where analysis needs tension steel"))
                continue
            area = sum(b.area for b in bars)
            limit = mat.as_min(span.fc, span.fy, span.bw, effective_depth(span, x, face))
            phi_mn = strength_at(span, x, face, compression_steel=options.compression_steel).phi_mn
            rows.append(at_least("as_min", "9.6.1.2, 9.6.1.3", place, area, min(limit, 4.0 / 3.0 * area * mu / phi_mn),
                                 "mm2", "the lesser of the minimum and 4/3 of the steel that analysis needs"))
    governing = max(rows, key=lambda r: r.ratio, default=None)
    if governing and governing.status == NG:
        return governing
    return no_data("as_min", "9.6.1.1", "some sections have less than the minimum: check that analysis needs no tension "
                   "steel there, or that 9.6.1.3 applies", face)


def _strength_along_span(span: Span, options: Options) -> List[Result]:
    """Mn+ against Mn- at each face, and Mn along the span.

    The strength provided only counts the developed part of each bar. The strength it is compared with counts all of
    them, so missing development never lowers the requirement.
    """
    out: List[Result] = []
    rules = span.rules

    def mn(x: float, face: str, developed: bool) -> float:
        if not span.bars_at(x, face):
            return 0.0
        return strength_at(span, x, face, compression_steel=options.compression_steel, developed=developed).mn

    for side, x in (("left", 0.0), ("right", span.ln)):
        out.append(at_least("positive_at_face", rules.strength_article, f"{side} face", mn(x, BOTTOM, True),
                            rules.face_fraction * mn(x, TOP, False), "kN.m", f"Mn+ >= Mn-/{1 / rules.face_fraction:.0f}"))
    largest = max(mn(x, face, False) for face in (TOP, BOTTOM) for x in (0.0, span.ln))
    name = "quarter_along_span" if rules.span_fraction == 0.25 else "fifth_along_span"
    for face in (TOP, BOTTOM):
        value, x = min((mn(x, face, True), x) for x in sample_points(span))
        out.append(at_least(name, rules.strength_article, f"{face} steel, x = {x:.0f} mm", value,
                            rules.span_fraction * largest, "kN.m",
                            f"Mn >= 1/{1 / rules.span_fraction:.0f} of the largest Mn at either face"))
    return out


def _flexure_demands(span: Span, options: Options) -> List[Result]:
    out: List[Result] = []
    for face, name in ((BOTTOM, "mu_pos"), (TOP, "mu_neg")):
        given = [d for d in span.demands if getattr(d, name) is not None]
        if not given:
            out.append(no_data("flexure", "9.5.1.1", f"no {name} from analysis", f"{face} steel"))
            continue
        rows = []
        for dem in given:
            # at a bar end, use the side with less reinforcement
            xs = [min(max(dem.x + dx, 0.0), span.ln) for dx in (-2 * TOL, 2 * TOL)]
            caps = [strength_at(span, x, face, compression_steel=options.compression_steel, developed=True,
                                shifted=True).phi_mn if span.bars_at(x, face) else 0.0 for x in xs]
            rows.append(at_most("flexure", "9.5.1.1", f"{face} steel, x = {dem.x:.0f} mm", abs(getattr(dem, name)),
                                min(caps), "kN.m", "developed steel only (25.4, 9.7.3.3)"))
        out.append(max(rows, key=lambda r: r.ratio))
    return out


# -------------------------------------------------------------------- shear
def _required_spacing(span: Span, piece: sh.Piece, strength: sh.PieceStrength, vu: float, vc: float) -> str:
    """Spacing that would work with the same legs, for a failing piece."""
    vs = vu / mat.PHI_SHEAR - vc
    if vs > strength.limit_stress:
        return "the section is too small (22.5.1.2)"
    if not piece.zone or vs <= 0:
        return "no stirrups here"
    s = piece.zone.av * min(span.fyt, span.rules.fyt_max) * strength.d / (vs * 1000.0)
    return f"same legs need s <= {5 * math.floor(s / 5):.0f} mm for strength"


def _capacity_shear(span: Span, cap: sh.CapacityShear, zero, options: Options) -> List[Result]:
    rules = span.rules
    if rules.capacity is None:
        return []                                          # only the shear from analysis applies
    article = "18.6.5" if rules.capacity == "mpr" else "18.4.2.3"
    if cap.gravity is None and rules.capacity == "mpr":
        return [no_data("shear_capacity", article, cap.gravity_note)]
    out: List[Result] = []
    moment = "Mpr" if rules.capacity == "mpr" else "Mn"
    slab = "with slab steel" if options.include_slab else "without slab steel"
    for piece in sh.pieces(span):
        strength = sh.piece_strength(span, piece)
        vc = strength.vc if zero is None or sh.piece_has_vc(piece, zero) else 0.0
        capacity = mat.PHI_SHEAR * (vc + strength.vs)
        limit = mat.PHI_SHEAR * (vc + strength.limit_stress)
        place = f"{where(piece.start, piece.end)}{', 2h' if piece.hinge else ''}"
        upper, lower = sh.design_bounds(span, cap, piece)
        note = "18.4.2.3(b), E doubled"
        if cap.gravity is not None:
            ve, sway, x = sh.piece_demand(cap, piece)
            if upper == ve:
                note = f"sway {sway} at x = {x:.0f}; {moment} {slab}; {cap.gravity_note}"
        note = f"{note}; Vc {'counted' if vc else '= 0'}; d = {strength.d:.0f} mm"

        def strength_row(vu: float) -> Result:
            return at_most("shear_capacity", f"{article}, 22.5", place, vu, capacity, "kN", note)

        def limit_row(vu: float) -> Result:
            return at_most("section_limit", "22.5.1.2", place, vu, limit, "kN")

        result = by_bounds(strength_row, upper, lower)
        if result.status == NG:
            result = replace(result, message=f"{note}; {_required_spacing(span, piece, strength, result.demand, vc)}")
        elif result.status == NO_DATA:
            result = replace(result, message="18.4.2.3(a) does not comply or is unknown: give vu_2e along the span")
        out += [result, by_bounds(limit_row, upper, lower)]
    return out


def _analysis_shear(span: Span) -> List[Result]:
    given = [d for d in span.demands if d.vu is not None]
    if not given:
        return [no_data("shear_analysis", "9.5.1.1", "no Vu from analysis")]
    rows = []
    for dem in given:
        for piece in sh.pieces(span):
            if piece.start - TOL <= dem.x <= piece.end + TOL:
                st = sh.piece_strength(span, piece)
                capacity = mat.PHI_SHEAR * (st.vc + min(st.vs, st.limit_stress))
                rows.append(at_most("shear_analysis", "9.5.1.1, 22.5", f"x = {dem.x:.0f} mm", abs(dem.vu), capacity, "kN"))
    return [max(rows, key=lambda r: r.ratio)]


# -------------------------------------------------------------------- transverse reinforcement
def _transverse(span: Span, cap: sh.CapacityShear, zero) -> List[Result]:
    out: List[Result] = []
    rules = span.rules
    for piece in sh.pieces(span):
        place = f"{where(piece.start, piece.end)}{', 2h' if piece.hinge else ''}"
        strength = sh.piece_strength(span, piece)
        z = piece.zone
        if z is None and rules.half_depth:
            out.append(Result("stirrup_spacing", rules.half_depth, NG, place, ratio=math.inf, message="no stirrups"))
            continue
        if z is not None and rules.hoops and piece.hinge:
            out += _hoops(span, piece, strength, place)
        elif z is not None and rules.half_depth:
            out.append(at_most("stirrup_spacing", rules.half_depth, place, z.s, strength.d / 2.0, "mm", "d/2"))

        vc = strength.vc if zero is None or sh.piece_has_vc(piece, zero) else 0.0
        upper, lower = sh.design_bounds(span, cap, piece)
        threshold = mat.PHI_SHEAR * mat.av_min_threshold(span.fc, span.lam, span.bw, strength.d) / 1000.0
        area = at_least("av_min", "9.6.3.4", place, z.av / z.s if z else 0.0,
                        mat.av_min_per_s(span.fc, span.fyt, span.bw), "mm2/mm")

        def spacing_row(vu: float) -> Result:
            needed = max(0.0, vu / mat.PHI_SHEAR - vc) * 1000.0
            return at_most("stirrup_spacing_shear", "9.7.6.2.2", place, z.s,
                           mat.s_max_shear(needed, span.fc, span.bw, strength.d), "mm")

        def area_row(vu: float) -> Result:
            return area if vu > threshold else Result("av_min", "9.6.3.1", OK, place,
                                                      message="not required: Vu is below the threshold")

        if z is not None:
            out.append(by_bounds(spacing_row, upper, lower))
        out.append(area if upper is None and area.status == OK else by_bounds(area_row, upper, lower))
    if rules.hoops:
        article = "18.6.4.4" if rules.hoops == "smf" else "18.4.2.4"
        for side in ("left", "right"):
            first = getattr(span, f"first_hoop_{side}")
            if first is None:
                out.append(no_data("first_hoop", article, "position of the first hoop not given", f"{side} face"))
            else:
                out.append(at_most("first_hoop", article, f"{side} face", first, 50.0, "mm"))
    return out


def _hoops(span: Span, piece: sh.Piece, strength: sh.PieceStrength, place: str) -> List[Result]:
    """Spacing and type of the hoops within 2h."""
    z, db_min = piece.zone, min(b.db for b in span.bars)
    if span.rules.hoops == "smf":
        multiple = mat.hoop_bar_multiple(span.fy)
        article, types = "18.6.4.4", "18.6.4.1, 18.6.4.3"
        limits = (strength.d / 4.0, 150.0, multiple * db_min)
        note = f"d/4 = {limits[0]:.0f}, 150 and {multiple} db = {limits[2]:.0f} mm"
    else:
        article, types = "18.4.2.4", "18.4.2.4"
        limits = (strength.d / 4.0, 300.0, 8.0 * db_min, 24.0 * z.db)
        note = f"d/4 = {limits[0]:.0f}, 300, 8 db = {limits[2]:.0f} and 24 dst = {limits[3]:.0f} mm"
    out = [at_most("stirrup_spacing", article, place, z.s, min(limits), "mm", note)]
    if z.closed is None:
        out.append(no_data("closed_hoops", types, "stirrup type not given", place))
    else:
        out.append(Result("closed_hoops", types, OK if z.closed else NG, place,
                          message="" if z.closed else "hoops or closed stirrups are required within 2h"))
    return out
