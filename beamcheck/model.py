"""Typed input model. The engine only sees these objects; CSV is one way to fill them.

Conventions, used everywhere:
- Lengths in mm, stresses in MPa, areas in mm2, forces in kN, line loads in kN/m, moments in kN.m.
- x runs along the clear span, from the face of the left support (x = 0) to the face of the right one (x = ln).
- y of a bar is its distance from the beam face it belongs to (top or bottom), never from mid-depth.
- "Positive" moment puts the bottom in tension; "negative" moment puts the top in tension.
- None means "not given". Zero is a real value.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Tuple

from .frames import RULES, FrameRules

TOP, BOTTOM = "top", "bottom"
TOL = 1.0  # mm
HOOK, STRAIGHT, THROUGH = "hook", "straight", "through"
ENDS = (HOOK, STRAIGHT, THROUGH)


class InputError(ValueError):
    """The input is inconsistent or incomplete, so the span cannot be checked."""


def bar_area(db: float) -> float:
    return math.pi * db * db / 4.0


@dataclass(frozen=True)
class BarGroup:
    """Bars of one diameter in one layer of one face, from x_start to x_end."""

    n: int
    db: float
    face: str
    layer: int = 1
    x_start: float = 0.0
    x_end: Optional[float] = None   # None = right face
    y: Optional[float] = None       # None = from cover, stirrup and layer
    # at an end that reaches the support: 'hook', 'straight' or 'through', and the length beyond the support face
    start: Optional[str] = None
    end: Optional[str] = None
    embed_start: Optional[float] = None
    embed_end: Optional[float] = None
    length: Optional[float] = None  # whole bar, to flag bars longer than the stock length

    @property
    def area(self) -> float:
        return self.n * bar_area(self.db)


@dataclass(frozen=True)
class StirrupZone:
    """Stirrups with one diameter, number of vertical legs and spacing, from x_start to x_end."""

    x_start: float
    x_end: Optional[float]          # None = right face
    db: float
    legs: int
    s: float
    closed: Optional[bool] = None   # hoops or closed stirrups per 18.6.4.3; None = not given
    seismic_hooks: Optional[bool] = None   # at both ends of the stirrups
    leg_spacing: Optional[float] = None    # largest distance between legs across the width, center to center

    @property
    def av(self) -> float:
        return self.legs * bar_area(self.db)


@dataclass(frozen=True)
class Splice:
    """Tension lap splice. db is the larger of the two bars, which is conservative."""

    face: str
    db: float
    x_start: float
    x_end: float
    layer: int = 1
    class_a: bool = False           # Table 25.5.2.1: both conditions for Class A are met


@dataclass(frozen=True)
class Demand:
    """Factored actions at one section, from analysis. Moments and shear are magnitudes."""

    x: float
    mu_pos: Optional[float] = None
    mu_neg: Optional[float] = None
    vu: Optional[float] = None
    vu_2e: Optional[float] = None   # IMF only: shear with E doubled (18.4.2.3(b))


@dataclass(frozen=True, eq=False)     # compared and cached by identity, which is much faster
class Span:
    id: str
    ln: float
    bw: float
    h: float
    cover: float                    # clear cover to the stirrup
    fc: float
    fy: float
    fyt: float
    bars: Tuple[BarGroup, ...]
    stirrups: Tuple[StirrupZone, ...]
    level: str = ""
    axis: str = ""
    frame_type: str = "SMF"
    lam: float = 1.0
    layer_gap: float = 25.0         # clear distance between layers
    # compression flange for positive moment
    bf: Optional[float] = None
    hf: Optional[float] = None
    # gravity: either line loads or the factored shear at each face
    w_dead: Optional[float] = None
    w_live: Optional[float] = None
    w_snow: Optional[float] = None
    sds: Optional[float] = None
    f_live: float = 1.0             # 1.0, or 0.5 where 5.3.3 allows it
    vg_left: Optional[float] = None
    vg_right: Optional[float] = None
    pu: Optional[float] = None      # factored compression including earthquake effects
    # slab steel parallel to the beam within the effective width
    slab_as: Optional[float] = None
    slab_fy: Optional[float] = None
    slab_y: Optional[float] = None  # from the top face
    # supports: c1 in the direction of the span, c2 perpendicular to it
    c1_left: Optional[float] = None
    c2_left: Optional[float] = None
    c1_right: Optional[float] = None
    c2_right: Optional[float] = None
    overhang_left: Optional[float] = None    # beam width beyond the column, larger side
    overhang_right: Optional[float] = None
    first_hoop_left: Optional[float] = None  # distance from the support face
    first_hoop_right: Optional[float] = None
    demands: Tuple[Demand, ...] = ()
    splices: Tuple[Splice, ...] = ()
    d_agg: Optional[float] = None            # nominal maximum aggregate size
    skin_spacing: Optional[float] = None     # vertical spacing of the skin bars, for h > 900 mm
    core_cover_left: Optional[float] = None  # from the far column face to the joint core
    core_cover_right: Optional[float] = None

    def __post_init__(self) -> None:
        self._check_numbers()
        self._check_bars()
        self._check_stirrups()
        self._check_loads()
        self._check_splices()
        for dem in self.demands:
            if not -TOL <= dem.x <= self.ln + TOL:
                raise InputError(f"{self.id}: demand at x = {dem.x:g} is outside the span (ln = {self.ln:g}).")

    # ---------------------------------------------------------------- validation
    def _check_numbers(self) -> None:
        for name in ("ln", "bw", "h", "cover", "fc", "fy", "fyt", "lam"):
            value = getattr(self, name)
            if value is None or not math.isfinite(value) or value <= 0:
                raise InputError(f"{self.id}: {name} must be greater than zero (got {value}).")
        for name in ("w_dead", "w_live", "w_snow", "sds", "f_live", "vg_left", "vg_right", "pu", "slab_as", "slab_fy",
                     "slab_y", "bf", "hf", "c1_left", "c2_left", "c1_right", "c2_right", "overhang_left",
                     "overhang_right", "first_hoop_left", "first_hoop_right", "layer_gap", "d_agg", "skin_spacing", "core_cover_left",
                     "core_cover_right"):
            value = getattr(self, name)
            if value is not None and not math.isfinite(value):
                raise InputError(f"{self.id}: {name} is not a finite number.")
            if value is not None and value < 0 and name != "pu":
                raise InputError(f"{self.id}: {name} cannot be negative (got {value:g}).")
        if self.frame_type.upper() not in RULES:
            raise InputError(f"{self.id}: frame type '{self.frame_type}' is not one of {', '.join(RULES)}.")
        if (self.bf is None) != (self.hf is None):
            raise InputError(f"{self.id}: give both bf and hf, or neither.")
        if self.bf is not None and (self.bf < self.bw or not 0 < self.hf < self.h):
            raise InputError(f"{self.id}: the flange needs bf >= bw and 0 < hf < h.")

    def _check_bars(self) -> None:
        for face in (TOP, BOTTOM):
            if not any(b.face == face for b in self.bars):
                raise InputError(f"{self.id}: there are no {face} bars.")
        for b in self.bars:
            if b.face not in (TOP, BOTTOM):
                raise InputError(f"{self.id}: bar face must be 'top' or 'bottom' (got '{b.face}').")
            if b.n < 1 or b.db <= 0 or b.layer < 1:
                raise InputError(f"{self.id}: every bar group needs n >= 1, db > 0 and layer >= 1.")
            self._check_range("bar group", b.x_start, b.x_end)
            for kind, embed, reaches, name in ((b.start, b.embed_start, b.x_start <= TOL, "start"),
                                               (b.end, b.embed_end, self.end_of(b) >= self.ln - TOL, "end")):
                if kind is not None and kind not in ENDS:
                    raise InputError(f"{self.id}: bar {name} must be one of {', '.join(ENDS)} (got '{kind}').")
                if (kind is not None or embed is not None) and not reaches:
                    raise InputError(f"{self.id}: {name} and embed_{name} only apply to bars that reach that support.")
                if embed is not None and (kind not in (HOOK, STRAIGHT) or embed < 0):
                    raise InputError(f"{self.id}: embed_{name} needs a hook or straight {name} and cannot be negative.")
            if b.length is not None and b.length <= 0:
                raise InputError(f"{self.id}: bar length must be greater than zero.")
            if b.y is not None and not 0 < b.y < self.h:
                raise InputError(f"{self.id}: bar position y = {b.y:g} is outside the section.")
        for b in self.bars:
            if b.y is None and self.bar_y(b) >= self.h:
                raise InputError(f"{self.id}: layer {b.layer} of the {b.face} bars does not fit in the section.")

    def _check_stirrups(self) -> None:
        for z in self.stirrups:
            if z.db <= 0 or z.legs < 2 or z.s <= 0:
                raise InputError(f"{self.id}: every stirrup zone needs db > 0, at least 2 legs and s > 0.")
            if z.leg_spacing is not None and z.leg_spacing <= 0:
                raise InputError(f"{self.id}: leg_spacing must be greater than zero.")
            self._check_range("stirrup zone", z.x_start, z.x_end)
        zones = self.sorted_zones()
        for a, b in zip(zones, zones[1:]):
            if b.x_start < self.end_of(a) - TOL:
                raise InputError(f"{self.id}: stirrup zones overlap near x = {b.x_start:g}.")

    def _check_range(self, what: str, start: float, end: Optional[float]) -> None:
        stop = self.ln if end is None else end
        if start < -TOL or stop > self.ln + TOL or stop <= start:
            raise InputError(f"{self.id}: {what} from {start:g} to {stop:g} does not fit in the span (ln = {self.ln:g}).")

    def _check_splices(self) -> None:
        for sp in self.splices:
            if sp.face not in (TOP, BOTTOM) or sp.db <= 0 or sp.layer < 1:
                raise InputError(f"{self.id}: every splice needs a face (top or bottom), db > 0 and layer >= 1.")
            if sp.x_end <= sp.x_start:
                raise InputError(f"{self.id}: a splice must end after it starts.")

    def _check_loads(self) -> None:
        given = (self.vg_left is not None, self.vg_right is not None)
        if given[0] != given[1]:
            raise InputError(f"{self.id}: give Vg at both faces, or at neither.")
        if given[0] and any(w is not None for w in (self.w_dead, self.w_live, self.w_snow)):
            raise InputError(f"{self.id}: give line loads or Vg, not both.")

    # ---------------------------------------------------------------- geometry
    @property
    def rules(self) -> FrameRules:
        return RULES[self.frame_type.upper()]

    def end_of(self, item) -> float:
        return self.ln if item.x_end is None else min(item.x_end, self.ln)

    def sorted_zones(self) -> list:
        return sorted(self.stirrups, key=lambda z: z.x_start)

    @property
    def stirrup_db(self) -> float:
        """Largest stirrup diameter in the span, used to place the bars."""
        return max((z.db for z in self.stirrups), default=10.0)

    def bar_y(self, bar: BarGroup) -> float:
        """Distance from the bar's own face to its center."""
        if bar.y is not None:
            return bar.y
        y = self.cover + self.stirrup_db
        for layer in range(1, bar.layer):
            same = [b.db for b in self.bars if b.face == bar.face and b.layer == layer]
            y += (max(same) if same else bar.db) + self.layer_gap
        return y + bar.db / 2.0

    def bars_at(self, x: float, face: str) -> list:
        return [b for b in self.bars if b.face == face and b.x_start - 1e-6 <= x <= self.end_of(b) + 1e-6]

    def breakpoints(self) -> list:
        """Positions where the longitudinal reinforcement changes, with both faces included."""
        points = {0.0, self.ln}
        for b in self.bars:
            points.add(max(0.0, b.x_start))
            points.add(self.end_of(b))
        merged: list = []
        for p in sorted(points):
            if not merged or p - merged[-1] > TOL:
                merged.append(p)
        merged[0], merged[-1] = 0.0, self.ln
        return merged

    def intervals(self) -> list:
        """(start, end) of each stretch with constant longitudinal reinforcement."""
        points = self.breakpoints()
        return list(zip(points, points[1:]))
