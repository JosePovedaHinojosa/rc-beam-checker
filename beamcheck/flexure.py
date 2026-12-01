"""Flexural strength by strain compatibility (22.2), for Mn, phi Mn and Mpr.

Steel is elastic-perfectly plastic with yield stress factor * fy, where factor is 1.0 for Mn and 1.25 for Mpr.
Solving equilibrium with 1.25 fy makes the stress block grow too, so Mpr is not simply 1.25 Mn.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from .anchorage import developed_fraction
from .materials import EPS_CU, ES, MPR_FACTOR, beta1, phi_flexure
from .model import BOTTOM, TOP, InputError, Span


@dataclass(frozen=True)
class Layer:
    area: float     # mm2
    depth: float    # mm from the extreme compression fiber
    fy: float       # MPa
    db: float       # mm


@dataclass(frozen=True)
class Strength:
    mn: float       # kN.m
    phi: float
    c: float        # mm
    a: float        # mm
    eps_t: float    # strain of the layer closest to the tension face

    @property
    def phi_mn(self) -> float:
        return self.phi * self.mn


def _concrete(a: float, bw: float, bf: float, hf: float, fc: float):
    """Compression force (N) and its depth (mm) for a block of depth a."""
    web, flange = 0.85 * fc * bw * a, 0.85 * fc * (bf - bw) * min(a, hf)
    total = web + flange
    depth = (web * a / 2.0 + flange * min(a, hf) / 2.0) / total if total > 0 else 0.0
    return total, depth


def section_strength(layers: Iterable[Layer], bw: float, h: float, fc: float, fy: float,
                     bf: Optional[float] = None, hf: float = 0.0, factor: float = 1.0,
                     compression_steel: bool = True) -> Strength:
    """Nominal strength of a beam section without axial force.

    With compression_steel=False, layers on the compression side of the neutral axis are ignored.
    """
    layers = list(layers)
    bf = bf or bw
    b1 = beta1(fc)

    def steel(c: float):
        for lay in layers:
            strain = EPS_CU * (lay.depth - c) / c       # tension is positive
            if strain < 0 and not compression_steel:
                continue
            limit = factor * lay.fy
            force = lay.area * max(-limit, min(limit, strain * ES))
            if strain < 0:
                # concrete displaced by compression bars, added gradually as the block covers them
                covered = min(1.0, max(0.0, (b1 * c - (lay.depth - lay.db / 2.0)) / lay.db))
                force += lay.area * 0.85 * fc * covered
            yield lay, force

    def residual(c: float) -> float:
        concrete, _ = _concrete(min(b1 * c, h), bw, bf, hf, fc)
        return concrete - sum(force for _, force in steel(c))

    lo, hi = 1e-3, 10.0 * h
    if residual(lo) >= 0 or residual(hi) <= 0:
        raise InputError("The section has no flexural equilibrium; check the bars.")
    while hi - lo > 1e-9:
        mid = 0.5 * (lo + hi)
        if residual(mid) < 0:
            lo = mid
        else:
            hi = mid
    c = 0.5 * (lo + hi)
    a = min(b1 * c, h)
    concrete, depth = _concrete(a, bw, bf, hf, fc)
    moment = sum(force * lay.depth for lay, force in steel(c)) - concrete * depth
    eps_t = EPS_CU * (max(lay.depth for lay in layers) - c) / c
    return Strength(mn=moment / 1e6, phi=phi_flexure(eps_t, fy), c=c, a=a, eps_t=eps_t)


def layers_for(span: Span, x: float, tension_face: str, include_slab: bool = False, developed: bool = False,
               shifted: bool = False) -> Sequence[Layer]:
    """All bars at x, with their depth measured from the compression face.

    With developed=True, each bar counts with the share of fy that it develops at x. shifted=True also applies
    9.7.3.3 to the tension bars.
    """
    layers = []
    for face in (TOP, BOTTOM):
        for bar in span.bars_at(x, face):
            y = span.bar_y(bar)
            area = bar.area
            if developed:
                area *= developed_fraction(span, bar, x, shifted and face == tension_face)
            if area > 0:
                layers.append(Layer(area, span.h - y if face == tension_face else y, span.fy, bar.db))
    if include_slab and tension_face == TOP:
        if span.slab_as is None:
            raise InputError(f"{span.id}: the slab steel was requested, but slab_as is not given.")
        if span.slab_as > 0:
            if span.slab_y is None:
                raise InputError(f"{span.id}: the slab steel needs slab_y, its distance from the top face.")
            layers.append(Layer(span.slab_as, span.h - span.slab_y, span.slab_fy or span.fy, 10.0))
    return layers


def strength_at(span: Span, x: float, tension_face: str, probable: bool = False, include_slab: bool = False,
                compression_steel: bool = True, developed: bool = False, shifted: bool = False) -> Strength:
    """Mn (or Mpr if probable) at x. The flange works in compression only for positive moment."""
    layers = layers_for(span, x, tension_face, include_slab, developed, shifted)
    if developed and not any(developed_fraction(span, b, x, shifted) > 0 for b in span.bars_at(x, tension_face)):
        return Strength(mn=0.0, phi=0.65, c=0.0, a=0.0, eps_t=0.0)
    flange = {"bf": span.bf, "hf": span.hf} if tension_face == BOTTOM and span.bf else {}
    return section_strength(layers, span.bw, span.h, span.fc, span.fy, factor=MPR_FACTOR if probable else 1.0,
                            compression_steel=compression_steel, **flange)


def effective_depth(span: Span, x: float, tension_face: str) -> float:
    """Depth to the centroid of the bars of one face. Slab steel is not included."""
    bars = span.bars_at(x, tension_face)
    if not bars:
        raise InputError(f"{span.id}: there are no {tension_face} bars at x = {x:g}.")
    total = sum(b.area for b in bars)
    return span.h - sum(b.area * span.bar_y(b) for b in bars) / total
