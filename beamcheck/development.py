"""Development and lap splice lengths, in mm (25.4, 25.5 and 18.8.5).

Uncoated bars. Straight bars use the shorter length of 25.4.2.3 and 25.4.2.4, with Ktr = 0 as 25.4.2.4 permits.
Hooks use psi_cc = psi_r = 1.0, as 25.4.3.2 permits. Both choices are conservative.
"""
from __future__ import annotations

import math

from .materials import SQRT_FC_MAX, is_grade_420
from .model import TOP, BarGroup, Span

MAX_LAP_DB = 36.0       # 25.5.1.1
MAX_JOINT_DB = 36.0     # 18.8.5.1 and 18.8.5.3


def _root(fc: float) -> float:
    return min(math.sqrt(fc), SQRT_FC_MAX)                  # 25.4.1.4


def psi_t(span: Span, bar: BarGroup) -> float:
    """Casting position: 1.3 with more than 300 mm of fresh concrete below the bar."""
    y = span.bar_y(bar)
    below = (span.h - y if bar.face == TOP else y) - bar.db / 2.0
    return 1.3 if below > 300.0 else 1.0


def psi_g(fy: float) -> float:
    if is_grade_420(fy):
        return 1.0
    return 1.15 if fy <= 555.0 else 1.3


def tie_steel_ok(span: Span, av_min_per_s: float) -> bool:
    """Stirrups along the whole span with at least the minimum area, as Table 25.4.2.3 asks along ld."""
    zones = span.sorted_zones()
    if not zones or zones[0].x_start > 60.0 or span.end_of(zones[-1]) < span.ln - 60.0:
        return False
    if any(b.x_start > span.end_of(a) + 1.0 for a, b in zip(zones, zones[1:])):
        return False
    return all(z.av / z.s >= av_min_per_s * (1.0 - 1e-9) for z in zones)


def ld_table(span: Span, bar: BarGroup, clear: float, stirrups_ok: bool) -> float:
    """Table 25.4.2.3, without the 300 mm minimum."""
    cover = _cover(span, bar)
    good = cover >= bar.db and ((clear >= bar.db and stirrups_ok) or clear >= 2.0 * bar.db)
    factor = (2.1 if _small(bar) else 1.7) if good else (1.4 if _small(bar) else 1.1)
    return span.fy * psi_t(span, bar) * psi_g(span.fy) / (factor * span.lam * _root(span.fc)) * bar.db


def ld_equation(span: Span, bar: BarGroup, clear: float) -> float:
    """Eq. (25.4.2.4a) with Ktr = 0, without the 300 mm minimum."""
    cb = min(_cover(span, bar) + bar.db / 2.0, (max(clear, 0.0) + bar.db) / 2.0)
    return ld_shortest(span, bar) * 2.5 / min(cb / bar.db, 2.5)


def ld_shortest(span: Span, bar: BarGroup) -> float:
    """Eq. (25.4.2.4a) with its largest confinement term, 2.5: no Ktr or bar position gives a shorter length."""
    size = 0.8 if _small(bar) else 1.0
    return span.fy * psi_t(span, bar) * size * psi_g(span.fy) / (1.1 * span.lam * _root(span.fc) * 2.5) * bar.db


def ld_straight(span: Span, bar: BarGroup, clear: float, stirrups_ok: bool, stress: float = 1.0) -> float:
    """The shorter of both lengths, without the 300 mm minimum. stress = 1.25 develops 1.25 fy."""
    return stress * min(ld_table(span, bar, clear, stirrups_ok), ld_equation(span, bar, clear))


def _small(bar: BarGroup) -> bool:
    return bar.db <= 19.5                                   # No. 19 and smaller


def _cover(span: Span, bar: BarGroup) -> float:
    """Clear cover, from the bar's own face or from the side of the beam."""
    return min(span.bar_y(bar) - bar.db / 2.0, span.cover + span.stirrup_db)


def ld_min(length: float) -> float:
    return max(length, 300.0)                               # 25.4.2.1(b)


def ldh(span: Span, bar: BarGroup, stress: float = 1.0) -> float:
    """25.4.3.1. The SI edition prints 21 where the conversion of 50 sqrt(psi) is 4.2; see docs/code_basis.md."""
    size = 1.0 if bar.db <= 29.5 else 1.15 if bar.db <= 36.5 else 1.3 if bar.db <= 43.5 else 1.5
    return max(stress * span.fy * size / (4.2 * span.lam * _root(span.fc)) * bar.db, 8.0 * bar.db, 150.0)


def ldh_joint(span: Span, bar: BarGroup) -> float:
    """Eq. (18.8.5.1), for a hook in the confined core of a joint of a special moment frame."""
    light = span.lam < 1.0
    lam = 0.75 if light else 1.0
    minimum = max(10.0 * bar.db, 190.0) if light else max(8.0 * bar.db, 150.0)
    return max(span.fy * bar.db / (5.4 * lam * _root(span.fc)), minimum)


def ld_joint(span: Span, bar: BarGroup) -> float:
    """18.8.5.3, for a straight bar entirely within the confined core."""
    return (3.25 if psi_t(span, bar) > 1.0 else 2.5) * ldh_joint(span, bar)


def lap_length(ld: float, class_a: bool) -> float:
    """Table 25.5.2.1, from ld without its 300 mm minimum."""
    return max((1.0 if class_a else 1.3) * ld, 300.0)
