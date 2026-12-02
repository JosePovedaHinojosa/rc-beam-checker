"""Capacity design shear (18.6.5, or 18.4.2.3 with Mn for IMF beams) and one-way shear strength (22.5).

Two sway directions are followed separately:
- sway "L": negative moment (Mpr-) at the left face and positive moment (Mpr+) at the right face;
- sway "R": positive moment at the left face and negative moment at the right face.

With shear positive at the left face under gravity, V(x) = Vg(x) + Vp in sway L and V(x) = Vg(x) - Vp in sway R.
Each sway uses its own Mpr pair, so the larger of the two is never paired with gravity at both ends.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from . import materials as mat
from .flexure import effective_depth, strength_at
from .model import BOTTOM, TOL, TOP, InputError, Span, StirrupZone

SWAYS = ("L", "R")


@dataclass(frozen=True)
class Gravity:
    """Factored gravity shear along the span, kN."""

    left: float
    right: float
    ln: float
    uniform: bool

    def at(self, x: float, side: int = 1) -> float:
        """Shear at x. side = -1 or +1 picks the value just left or right of a jump."""
        if self.uniform:
            return self.left - (self.left + self.right) * x / self.ln
        # Only the face values are known. Keeping them constant up to midspan covers a point load there.
        mid = self.ln / 2.0
        return self.left if x < mid or (x == mid and side < 0) else -self.right


@dataclass(frozen=True)
class CapacityShear:
    mpr: Dict[str, float]            # left_neg, left_pos, right_neg, right_pos (kN.m)
    vp: Dict[str, float]             # kN, by sway
    gravity: Optional[Gravity]       # None = not enough data
    gravity_note: str

    def demand(self, x: float, side: int = 1) -> Tuple[float, str]:
        """Largest |V| at x and the sway that causes it."""
        vg = self.gravity.at(x, side)
        values = {"L": abs(vg + self.vp["L"]), "R": abs(vg - self.vp["R"])}
        sway = max(values, key=values.get)
        return values[sway], sway

    @property
    def ve(self) -> Dict[str, float]:
        """Ve at each face."""
        return {"left": self.demand(0.0)[0], "right": self.demand(self.gravity.ln)[0]}


@dataclass(frozen=True)
class Piece:
    """A stretch with one stirrup zone, fully inside or outside the 2h regions."""

    start: float
    end: float
    zone: Optional[StirrupZone]
    region: Optional[str]            # "left" and/or "right" when inside 2h; None outside

    @property
    def hinge(self) -> bool:
        return self.region is not None


@dataclass(frozen=True)
class PieceStrength:
    d: float
    vc: float                        # kN, nominal; before applying 18.6.5.2
    vs: float                        # kN, nominal
    limit_stress: float              # kN, nominal, 0.66 sqrt(f'c) bw d
    av_min_ok: bool


def gravity_shear(span: Span) -> Tuple[Optional[Gravity], str]:
    """Vg = wu ln / 2 with wu = (1.2 + 0.2 SDS) D + f L + 0.2 S (Fig. R18.6.5 and 5.3.3)."""
    if span.vg_left is not None:
        return Gravity(span.vg_left, span.vg_right, span.ln, uniform=False), "given Vg, constant up to midspan"
    if span.w_dead is None:
        return None, "no gravity load: give line loads or the factored Vg at both faces"
    if span.w_live is None:
        return None, "w_live is missing: enter 0 if there is no live load"
    if span.sds is None:
        return None, "SDS is missing: wu needs the vertical earthquake effect 0.2 SDS D"
    wu = (1.2 + 0.2 * span.sds) * span.w_dead + span.f_live * span.w_live + 0.2 * (span.w_snow or 0.0)
    vg = wu * span.ln / 2000.0
    return Gravity(vg, vg, span.ln, uniform=True), f"wu = {wu:.2f} kN/m, {span.f_live:g} L"


def capacity_shear(span: Span, include_slab: bool = False, compression_steel: bool = True) -> CapacityShear:
    mpr = {}
    probable = span.rules.capacity == "mpr"
    for side, x in (("left", 0.0), ("right", span.ln)):
        for sign, face in (("neg", TOP), ("pos", BOTTOM)):
            if not span.bars_at(x, face):
                raise InputError(f"{span.id}: there are no {face} bars at the {side} face.")
            mpr[f"{side}_{sign}"] = strength_at(span, x, face, probable=probable, include_slab=include_slab,
                                                compression_steel=compression_steel).mn
    vp = {"L": (mpr["left_neg"] + mpr["right_pos"]) / span.ln * 1000.0,
          "R": (mpr["left_pos"] + mpr["right_neg"]) / span.ln * 1000.0}
    gravity, note = gravity_shear(span)
    return CapacityShear(mpr, vp, gravity, note)


def pieces(span: Span) -> List[Piece]:
    """Split the span at the stirrup zones, at the ends of the 2h regions and at midspan."""
    two_h = 2.0 * span.h if span.rules.hoops or span.rules.vc_rule else 0.0
    zones = span.sorted_zones()
    cuts = [0.0, span.ln, span.ln / 2.0]
    cuts += [x for x in (two_h, span.ln - two_h) if 0.0 < x < span.ln]
    for z in zones:
        cuts += [max(0.0, z.x_start), span.end_of(z)]
    points: List[float] = []
    for x in sorted(cuts):
        if not points or x - points[-1] > TOL:
            points.append(x)
    points[0], points[-1] = 0.0, span.ln
    result = []
    for start, end in zip(points, points[1:]):
        mid = 0.5 * (start + end)
        zone = next((z for z in zones if z.x_start <= mid <= span.end_of(z)), None)
        regions = [name for name, inside in (("left", mid < two_h), ("right", mid > span.ln - two_h)) if inside]
        result.append(Piece(start, end, zone, "+".join(regions) or None))
    return result


def _sections(span: Span, start: float, end: float) -> List[float]:
    """One point inside every stretch of constant reinforcement that the piece touches."""
    return [0.5 * (max(a, start) + min(b, end)) for a, b in span.intervals() if min(b, end) - max(a, start) > 1e-6]


def shear_depth(span: Span, start: float, end: float) -> float:
    """Smallest d of either face within the stretch, because the moment can have either sign."""
    depths = []
    for x in _sections(span, start, end):
        found = [effective_depth(span, x, face) for face in (TOP, BOTTOM) if span.bars_at(x, face)]
        if not found:
            raise InputError(f"{span.id}: there are no longitudinal bars at x = {x:.0f}.")
        depths += found
    return min(depths)


def piece_strength(span: Span, piece: Piece) -> PieceStrength:
    d = shear_depth(span, piece.start, piece.end)
    rho = min(sum(b.area for b in span.bars_at(x, face)) / (span.bw * d)
              for x in _sections(span, piece.start, piece.end) for face in (TOP, BOTTOM))
    av_s = piece.zone.av / piece.zone.s if piece.zone else 0.0
    av_min_ok = av_s >= mat.av_min_per_s(span.fc, span.fyt, span.bw) * (1.0 - 1e-9)
    return PieceStrength(
        d=d,
        vc=mat.vc_nominal(span.fc, span.lam, span.bw, d, rho, av_min_ok) / 1000.0,
        vs=mat.vs_nominal(piece.zone.av, span.fyt, d, piece.zone.s,
                          span.rules.fyt_max) / 1000.0 if piece.zone else 0.0,
        limit_stress=mat.section_shear_limit(span.fc, 0.0, span.bw, d) / 1000.0,
        av_min_ok=av_min_ok,
    )


def design_strength(span: Span, piece: Piece, zero: Optional[Dict[str, bool]]) -> Tuple[float, float, float, PieceStrength]:
    """phi Vn, phi times the section limit (22.5.1.2) and the Vc used, all in kN, with the strength of the piece."""
    st = piece_strength(span, piece)
    vc = st.vc if zero is None or piece_has_vc(piece, zero) else 0.0
    return mat.PHI_SHEAR * (vc + st.vs), mat.PHI_SHEAR * (vc + st.limit_stress), vc, st


def piece_demand(cap: CapacityShear, piece: Piece) -> Tuple[float, str, float]:
    """Largest demand in the piece, its sway and its position. Vg is linear between cuts, so the ends govern."""
    ends = [(*cap.demand(piece.start, +1), piece.start), (*cap.demand(piece.end, -1), piece.end)]
    return max(ends, key=lambda item: item[0])


def vc_is_zero(span: Span, cap: CapacityShear) -> Dict[str, bool]:
    """18.6.5.2 for each 2h region: (a) the earthquake part is at least half of the maximum shear
    in the region, and (b) Pu < Ag f'c / 20. A missing Pu counts as zero, which is the safe side."""
    if not span.rules.vc_rule:
        return {"left": False, "right": False}
    low_axial = (span.pu or 0.0) * 1000.0 < span.bw * span.h * span.fc / 20.0
    result = {}
    for side, start, end in (("left", 0.0, min(2.0 * span.h, span.ln)),
                             ("right", max(0.0, span.ln - 2.0 * span.h), span.ln)):
        v_max, sway = max((cap.demand(start, +1), cap.demand(end, -1)), key=lambda item: item[0])
        result[side] = low_axial and cap.vp[sway] >= 0.5 * v_max
    return result


def piece_has_vc(piece: Piece, zero: Dict[str, bool]) -> bool:
    return not (piece.hinge and any(zero[r] for r in piece.region.split("+")))


def analysis_bounds(span: Span, piece: Piece, name: str) -> Tuple[Optional[float], float]:
    """Upper and lower bounds of the largest 'vu' or 'vu_2e' in a piece.

    The upper bound also takes the closest section on each side, and is None if a side has none. A single section
    inside the piece, such as midspan, can prove that the piece fails but not that it complies.
    """
    given = sorted((d.x, abs(getattr(d, name))) for d in span.demands if getattr(d, name) is not None)
    inside = [v for x, v in given if piece.start - TOL <= x <= piece.end + TOL]
    before = [(x, v) for x, v in given if x <= piece.start + TOL]
    after = [(x, v) for x, v in given if x >= piece.end - TOL]
    lower = max(inside, default=0.0)
    if not before or not after:
        return None, lower
    edges = [v for x, v in before if x == before[-1][0]] + [v for x, v in after if x == after[0][0]]
    return max(inside + edges), lower


def design_bounds(span: Span, cap: CapacityShear, piece: Piece) -> Tuple[Optional[float], float]:
    """Bounds of the shear that sets the stirrup limits of a piece. They are equal under capacity design."""
    if span.rules.capacity is None:
        return analysis_bounds(span, piece, "vu")
    ve = piece_demand(cap, piece)[0] if cap.gravity is not None else None
    if span.rules.capacity == "mpr":
        return ve, ve or 0.0
    # 18.4.2.3: the lesser of (a) and (b)
    upper, lower = analysis_bounds(span, piece, "vu_2e")
    known = [v for v in (ve, upper) if v is not None]
    return min(known, default=None), min(ve, lower) if ve is not None else 0.0
