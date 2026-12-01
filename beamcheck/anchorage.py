"""Bar layout across the width, and how much of its strength each bar develops along the span."""
from __future__ import annotations

import math
from functools import lru_cache
from typing import List, Optional, Tuple

from . import development as dev
from . import materials as mat
from .model import HOOK, STRAIGHT, TOL, BarGroup, Span, Splice


SPLICE_TOL = 10.0       # mm, between the declared splice and the ends of its bars


def splice_bars(span: Span, sp: Splice) -> Tuple[List[BarGroup], List[BarGroup]]:
    """Bars that end and bars that start at the two ends of a splice. Other bars cut within it do not belong to it."""
    bars = [b for b in span.bars if (b.face, b.layer) == (sp.face, sp.layer)]
    return ([b for b in bars if abs(span.end_of(b) - sp.x_end) <= SPLICE_TOL and b.x_start < sp.x_start],
            [b for b in bars if abs(b.x_start - sp.x_start) <= SPLICE_TOL and span.end_of(b) > sp.x_end])


def lapped_pairs(span: Span, x: float, face: str, layer: int) -> int:
    """Bars that sit in contact with another one at x, inside a declared lap splice."""
    pairs = 0
    for sp in span.splices:
        if (sp.face, sp.layer) == (face, layer) and sp.x_start <= x <= sp.x_end:
            ending, starting = splice_bars(span, sp)
            pairs += min(sum(b.n for b in ending), sum(b.n for b in starting))
    return pairs


def clear_spacing(span: Span, x: float, face: str, layer: int, stacked: bool = False) -> Optional[float]:
    """Clear distance between the bars of a layer, spread evenly between the stirrup legs. None with one position.

    Lapped bars touch and sit side by side, or one over the other with stacked=True, which leaves more room.
    """
    bars = [b for b in span.bars_at(x, face) if b.layer == layer]
    pairs = lapped_pairs(span, x, face, layer)
    positions = sum(b.n for b in bars) - pairs
    if positions < 2:
        return None
    width = span.bw - 2.0 * (span.cover + span.stirrup_db) - sum(b.n * b.db for b in bars)
    if stacked and pairs:
        # one bar of each pair takes no width; using the thickest ones is the most favorable case
        diameters = sorted(b.db for sp in span.splices if (sp.face, sp.layer) == (face, layer)
                           and sp.x_start <= x <= sp.x_end for b in splice_bars(span, sp)[0] for _ in range(b.n))
        width += sum(diameters[-pairs:])
    return width / (positions - 1)


def center_spacing(span: Span, x: float, face: str) -> Optional[float]:
    """Average distance between the centers of the bars closest to the face. None with one position."""
    bars = [b for b in span.bars_at(x, face) if b.layer == 1]
    positions = sum(b.n for b in bars) - lapped_pairs(span, x, face, 1)
    if positions < 2:
        return None
    corner = min(b.db for b in bars)
    return (span.bw - 2.0 * (span.cover + span.stirrup_db) - corner) / (positions - 1)


@lru_cache(maxsize=4096)
def straight_length(span: Span, bar: BarGroup, stress: float = 1.0) -> float:
    """ld of a bar without its 300 mm minimum, with the tightest spacing found along the bar."""
    inside = [0.5 * (max(a, bar.x_start) + min(b, span.end_of(bar))) for a, b in span.intervals()
              if min(b, span.end_of(bar)) - max(a, bar.x_start) > 1e-6]
    clears = [c for c in (clear_spacing(span, x, bar.face, bar.layer) for x in inside) if c is not None]
    ties = dev.tie_steel_ok(span, mat.av_min_per_s(span.fc, span.fyt, span.bw))
    return dev.ld_straight(span, bar, min(clears, default=math.inf), ties, stress)


def embedment_needed(span: Span, bar: BarGroup, kind: str, stress: float = 1.0) -> float:
    """Length beyond the face of the support that develops the bar.

    Beams of special moment frames use 18.8.5, which relies on the confined core of the joint. Others use 25.4.
    """
    if span.rules.hoops == "smf" and bar.db <= dev.MAX_JOINT_DB:
        return dev.ldh_joint(span, bar) if kind == HOOK else dev.ld_joint(span, bar)
    return dev.ldh(span, bar, stress) if kind == HOOK else dev.ld_min(straight_length(span, bar, stress))


def developed_fraction(span: Span, bar: BarGroup, x: float, shifted: bool = False) -> float:
    """Share of fy the bar can develop at x, from 0 to 1, taking the weaker of its two ends.

    - An end inside the span is a straight cut-off. With shifted=True, the bar does not count within the greater of
      d and 12 db of that end (9.7.3.3), except at a declared lap splice.
    - An end at a support uses its hook or straight embedment if given. Without that data it counts in full, and
      the anchorage check reports NO DATA.
    """
    if not bar.x_start - 1e-6 <= x <= span.end_of(bar) + 1e-6:
        return 0.0
    ld = dev.ld_min(straight_length(span, bar))
    reach = max(span.h - span.bar_y(bar), 12.0 * bar.db)
    fraction = 1.0
    for end, kind, embed, at_support in (
            (bar.x_start, bar.start, bar.embed_start, bar.x_start <= TOL),
            (span.end_of(bar), bar.end, bar.embed_end, span.end_of(bar) >= span.ln - TOL)):
        distance = abs(x - end)
        if at_support:
            if kind in (HOOK, STRAIGHT) and embed is not None:
                fraction = min(fraction, (distance + embed) / embedment_needed(span, bar, kind))
            continue
        lapped = any(bar in group and abs(end - edge) <= SPLICE_TOL for sp in span.splices
                     for group, edge in zip(splice_bars(span, sp), (sp.x_end, sp.x_start)))
        if shifted and not lapped and distance < reach - 1e-6:
            return 0.0
        fraction = min(fraction, distance / ld)
    return max(0.0, min(1.0, fraction))


def sample_points(span: Span) -> List[float]:
    """Both sides of every bar end and the middle of every stretch between them.

    Between bar ends, the developed area is a sum of concave functions of x, so its minimum is at one of these points.
    """
    points = {0.0, span.ln}
    for a, b in span.intervals():
        points |= {0.5 * (a + b), min(a + 2.0 * TOL, b), max(b - 2.0 * TOL, a)}
    return sorted(points)


def core_distance(span: Span, side: str) -> Optional[float]:
    """Distance from the face of the support to the far face of the joint core."""
    c1, cover = getattr(span, f"c1_{side}"), getattr(span, f"core_cover_{side}")
    return None if c1 is None or cover is None else c1 - cover


def bar_end(bar: BarGroup, span: Span, side: str):
    """(reaches the support, kind, embedment) of a bar at one side of the span."""
    if side == "left":
        return bar.x_start <= TOL, bar.start, bar.embed_start
    return span.end_of(bar) >= span.ln - TOL, bar.end, bar.embed_end
