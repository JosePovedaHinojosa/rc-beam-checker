"""All checks of one span. Every result names its provision, demand, capacity and status."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import materials as mat
from . import shear as sh
from .flexure import effective_depth, strength_at
from .model import BOTTOM, TOL, TOP, Span

OK, NG, NO_DATA, WARN, INCOMPLETE = "OK", "NG", "NO DATA", "WARN", "INCOMPLETE"

NOT_COVERED = (
    "bar development, cut-offs and hooks", "lap and mechanical splices",
    "lateral support of bars (18.6.4.2) and leg spacing across the width",
    "seismic hooks of the stirrups outside 2h (18.6.4.5)", "concentrated loads within 2h (9.9.1.1(b))", "bar spacing, crack control and skin steel",
    "bar size through the joints (18.8.2.3)", "torsion", "deflection", "IMF, OMF and gravity beams",
)


@dataclass(frozen=True)
class Result:
    check: str
    article: str
    status: str
    location: str = ""
    demand: Optional[float] = None
    capacity: Optional[float] = None
    unit: str = ""
    ratio: Optional[float] = None      # above 1 does not comply, whatever the check
    message: str = ""


@dataclass
class Options:
    include_slab: bool = False         # slab steel in Mpr; off by default
    compression_steel: bool = True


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


def _ratio(demand: float, capacity: float) -> float:
    if capacity <= 0:
        return math.inf if demand > 0 else 0.0
    return demand / capacity


def _status(ratio: float) -> str:
    return OK if ratio <= 1.0 + 1e-6 else NG


def at_most(check, article, location, value, limit, unit, message="") -> Result:
    ratio = _ratio(value, limit)
    return Result(check, article, _status(ratio), location, value, limit, unit, ratio, message)


def at_least(check, article, location, value, limit, unit, message="") -> Result:
    """The limit is the demand and the value is the capacity, so the ratio still fails above 1."""
    ratio = _ratio(limit, value)
    return Result(check, article, _status(ratio), location, limit, value, unit, ratio, message)


def no_data(check, article, message, location="") -> Result:
    return Result(check, article, NO_DATA, location, message=message)


def where(start: float, end: float) -> str:
    return f"x = {start:.0f}-{end:.0f} mm"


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
    return report


# -------------------------------------------------------------------- materials and geometry
def _materials(span: Span) -> List[Result]:
    return [
        at_least("fc_min", "19.2.1.1", "", span.fc, mat.FC_MIN_SMF, "MPa"),
        at_most("fy_max", "20.2.2.4(a)", "", span.fy, mat.FY_MAX_SMF, "MPa"),
        at_most("fyt_max", "20.2.2.4(a)", "", span.fyt, mat.FYT_MAX_SMF, "MPa"),
    ]


def _geometry(span: Span) -> List[Result]:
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
    if span.ln <= 4.0 * span.h:
        out.append(Result("deep_beam", "9.9.1.1(a)", WARN, "", span.ln, 4.0 * span.h, "mm",
                          message="ln <= 4h: if struts can form between loads and supports, it is a deep beam (9.9)"))
    if span.pu is not None and span.pu * 1000.0 > span.bw * span.h * span.fc / 10.0:
        out.append(no_data("axial_hoops", "18.6.4.6", "Pu > Ag f'c/10 needs column hoops; not covered yet"))
    return out


# -------------------------------------------------------------------- longitudinal reinforcement
def _longitudinal(span: Span, options: Options) -> List[Result]:
    out: List[Result] = []
    stretches = [(a, b, 0.5 * (a + b)) for a, b in span.intervals()]
    mn = {}
    for face in (TOP, BOTTOM):
        counts = [(sum(b.n for b in span.bars_at(x, face)), a, b) for a, b, x in stretches]
        n, a, b = min(counts, key=lambda item: item[0])
        out.append(at_least("two_continuous_bars", "18.6.3.1", f"{face}, {where(a, b)}", n, 2, "bars"))
        low, high, tension = [], [], []
        for a, b, x in stretches:
            bars = span.bars_at(x, face)
            strength = strength_at(span, x, face, compression_steel=options.compression_steel)
            mn[(face, x)] = strength.mn if bars else 0.0
            place = f"{face}, {where(a, b)}"
            if not bars:
                low.append(at_least("as_min", "9.6.1.2", place, 0.0, mat.as_min(span.fc, span.fy, span.bw, span.h), "mm2",
                                    "no bars; the limit uses h instead of d"))
                continue
            area, d = sum(bar.area for bar in bars), effective_depth(span, x, face)
            low.append(at_least("as_min", "9.6.1.2", place, area, mat.as_min(span.fc, span.fy, span.bw, d), "mm2"))
            high.append(at_most("rho_max", "18.6.3.1", place, area / (span.bw * d), mat.rho_max_smf(span.fy), "-"))
            tension.append(at_least("tension_controlled", "9.3.3.1", place, strength.eps_t,
                                    mat.yield_strain(span.fy) + 0.003, "-"))
        for group in (low, high, tension):
            if group:
                out.append(max(group, key=lambda r: r.ratio))

    first, last = stretches[0][2], stretches[-1][2]
    faces = {"left": first, "right": last}
    for side, x in faces.items():
        out.append(at_least("positive_at_face", "18.6.3.2", f"{side} face", mn[(BOTTOM, x)], 0.5 * mn[(TOP, x)], "kN.m",
                            "Mn+ >= Mn-/2"))
    largest = max(mn[(face, x)] for face in (TOP, BOTTOM) for x in faces.values())
    for face in (TOP, BOTTOM):
        a, b, x = min(stretches, key=lambda item: mn[(face, item[2])])
        out.append(at_least("quarter_along_span", "18.6.3.2", f"{face} steel, {where(a, b)}", mn[(face, x)],
                            0.25 * largest, "kN.m", "Mn >= 1/4 of the largest Mn at either face"))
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
            caps = [strength_at(span, x, face, compression_steel=options.compression_steel).phi_mn
                    if span.bars_at(x, face) else 0.0 for x in xs]
            rows.append(at_most("flexure", "9.5.1.1", f"{face} steel, x = {dem.x:.0f} mm", abs(getattr(dem, name)),
                                min(caps), "kN.m", "bars count in full from end to end; development is not checked"))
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
    s = piece.zone.av * min(span.fyt, mat.FYT_MAX_SMF) * strength.d / (vs * 1000.0)
    return f"same legs need s <= {5 * math.floor(s / 5):.0f} mm for strength"


def _capacity_shear(span: Span, cap: sh.CapacityShear, zero, options: Options) -> List[Result]:
    if cap.gravity is None:
        return [no_data("shear_capacity", "18.6.5", cap.gravity_note)]
    out: List[Result] = []
    slab = "with slab steel" if options.include_slab else "without slab steel"
    for piece in sh.pieces(span):
        strength = sh.piece_strength(span, piece)
        vu, sway, x = sh.piece_demand(cap, piece)
        vc = strength.vc if sh.piece_has_vc(piece, zero) else 0.0
        capacity = mat.PHI_SHEAR * (vc + strength.vs)
        place = f"{where(piece.start, piece.end)}{', 2h' if piece.hinge else ''}"
        res = at_most("shear_capacity", "18.6.5, 22.5", place, vu, capacity, "kN")
        note = (f"sway {sway} at x = {x:.0f}; Vc {'counted' if vc else '= 0'}; d = {strength.d:.0f} mm; "
                f"Mpr {slab}; {cap.gravity_note}")
        if res.status == NG:
            note += f"; {_required_spacing(span, piece, strength, vu, vc)}"
        out.append(Result(res.check, res.article, res.status, place, vu, capacity, "kN", res.ratio, note))
        out.append(at_most("section_limit", "22.5.1.2", place, vu, mat.PHI_SHEAR * (vc + strength.limit_stress), "kN"))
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
    db_min = min(b.db for b in span.bars)
    multiple = mat.hoop_bar_multiple(span.fy)
    for piece in sh.pieces(span):
        place = f"{where(piece.start, piece.end)}{', 2h' if piece.hinge else ''}"
        strength = sh.piece_strength(span, piece)
        if piece.zone is None:
            out.append(Result("stirrup_spacing", "18.6.4", NG, place, ratio=math.inf, message="no stirrups"))
            continue
        z = piece.zone
        if piece.hinge:
            limit = min(strength.d / 4.0, 150.0, multiple * db_min)
            out.append(at_most("stirrup_spacing", "18.6.4.4", place, z.s, limit, "mm",
                               f"d/4 = {strength.d / 4:.0f}, 150 and {multiple} db = {multiple * db_min:.0f} mm"))
            if z.closed is None:
                out.append(no_data("closed_hoops", "18.6.4.1, 18.6.4.3", "stirrup type not given", place))
            else:
                out.append(Result("closed_hoops", "18.6.4.1, 18.6.4.3", OK if z.closed else NG, place,
                                  message="" if z.closed else "hoops or closed stirrups are required within 2h"))
        else:
            out.append(at_most("stirrup_spacing", "18.6.4.5", place, z.s, strength.d / 2.0, "mm", "d/2"))
        if cap.gravity is not None:
            vu, _, _ = sh.piece_demand(cap, piece)
            vc = strength.vc if sh.piece_has_vc(piece, zero) else 0.0
            vs_required = max(0.0, vu / mat.PHI_SHEAR - vc) * 1000.0
            out.append(at_most("stirrup_spacing_shear", "9.7.6.2.2", place, z.s,
                               mat.s_max_shear(vs_required, span.fc, span.bw, strength.d), "mm"))
            threshold = mat.PHI_SHEAR * mat.av_min_threshold(span.fc, span.lam, span.bw, strength.d) / 1000.0
            if vu > threshold:
                out.append(at_least("av_min", "9.6.3.4", place, z.av / z.s,
                                    mat.av_min_per_s(span.fc, span.fyt, span.bw), "mm2/mm"))
            else:
                out.append(Result("av_min", "9.6.3.1", OK, place, message="not required: Vu is below the threshold"))
    for side in ("left", "right"):
        first = getattr(span, f"first_hoop_{side}")
        if first is None:
            out.append(no_data("first_hoop", "18.6.4.4", "position of the first hoop not given", f"{side} face"))
        else:
            out.append(at_most("first_hoop", "18.6.4.4", f"{side} face", first, 50.0, "mm"))
    return out
