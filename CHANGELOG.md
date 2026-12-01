# Changelog

## 0.1.0 — 2026-11-30

First version: the core for special moment frames (phase 1).

- Span model with bar groups and stirrup zones. A missing value is never treated as zero or OK.
- Mn, φMn and Mpr by strain compatibility, with compression steel, a T flange and optional slab steel.
- Capacity design shear in both sway directions, checked in every stirrup zone, with Vc = 0 per 18.6.5.2 and the spacing that would work.
- Geometry, material, longitudinal and stirrup checks for SMF beams.
- Optional checks against factored actions from analysis.
- CSV input and output in SI or kgf-cm, and a command line.
