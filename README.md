# RC Beam Checker

ACI 318-25 checks for reinforced concrete beams, **span by span**, using the actual bars and stirrup zones.

It complements [rc-column-checker](https://github.com/JosePovedaHinojosa/rc-column-checker), which stores one beam section per column face and therefore has no span, no stirrup zones and no beam shear check.

**Version 0.1.0 covers special moment frames (SMF) from the command line.** A web interface, IMF, OMF and gravity beams come in later phases.

> This tool supports an engineering review. It does not replace the judgment of the engineer of record. Check the input, the assumptions and the list of what is not checked.

## What it checks

| Group | Checks | ACI 318-25 |
|---|---|---|
| Capacity design shear | Ve from Mpr in both sway directions plus Vg, Vc = 0 within 2h, D/C in **every stirrup zone**, section limit, spacing that would work | 18.6.5, 22.5 |
| Shear from analysis | φVn against Vu at each given section | 9.5, 22.5 |
| Flexure | φMn⁺ and φMn⁻ against Mu at each given section, with compression steel and a T flange | 9.5, 22.2, 22.3 |
| Longitudinal steel | Minimum steel, maximum ratio, two continuous bars, tension-controlled sections, Mn⁺ ≥ Mn⁻/2 at each face, ¼ of the largest Mn along the span | 9.3.3, 9.6.1, 18.6.3 |
| Stirrups | Spacing inside and outside 2h, first hoop, closed hoops within 2h, minimum area, maximum spacing for shear | 9.6.3, 9.7.6.2, 18.6.4 |
| Geometry and materials | Clear span, width, beam overhang beyond the column, deep beam warning, limits on f'c, fy and fyt | 9.9, 18.6.2, 19.2.1, 20.2.2.4 |

**Not checked yet:** bar development, cut-offs and hooks; splices; lateral support of bars (18.6.4.2) and leg spacing across the width; seismic hooks of the stirrups outside 2h; concentrated loads within 2h; bar spacing, crack control and skin steel; bar size through the joints; torsion; deflection; beams with Pu > Ag·f'c/10. Every run prints this list. For a span with a high Pu, the results also show `NO DATA`.

## Statuses

- **OK**, **NG**: the check was done. A ratio above 1 never complies, whatever the check.
- **NO DATA**: an input is missing. Missing data is never reported as OK.
- **WARN**: something to review, such as a possible deep beam.

A span is **NG** if any check is NG, **INCOMPLETE** if data is missing, and **OK** only if every check is complete. **ERROR** means that the input of the span is inconsistent; the other spans are still checked.

## Quick start

Python 3.11. The checks need only the standard library.

```bash
cd examples/smf_two_spans
python ../../main.py --spans spans.csv --bars bars.csv --stirrups stirrups.csv --demands demands.csv --outdir out
```

The example has one span that complies (B1) and one that does not (B2). The run writes `results.csv`, with one row per check, and `summary.csv`, with one row per span.

| Option | Meaning |
|---|---|
| `--units kgf-cm` | Read and write cm, cm², kgf/cm², tf, tf·m and tf/m. The default is `si`: mm, mm², MPa, kN, kN·m and kN/m. Diameters are always in mm, and locations and messages in mm and kN/m |
| `--slab-in-mpr` | Include the slab steel (`slab_as`) in Mpr⁻. Off by default; the summary shows which was used |
| `--no-compression-steel` | Ignore the compression steel in Mn and Mpr, as in hand calculations |

The exit code is 0 when every span was checked, even if some are NG, and 1 if there was an input error.

## Conventions

- `x` is measured along the **clear span**, from the face of the left support (`x = 0`) to the face of the right one (`x = ln`).
- Positive moment puts the bottom bars in tension.
- `c1` is the column dimension along the span, and `c2` the one across it.
- `y` is the distance from a bar's center to **its own face** (top or bottom). If it is blank, it comes from the cover, the stirrup and the layers.
- **A blank cell means "not given". Zero is a real value.** Unknown columns are rejected, so a typo cannot hide an input.

## Input files

Required columns are in bold.

**spans.csv**

| Column | Meaning |
|---|---|
| **span_id, ln, bw, h, cover** | `cover` is the clear cover to the stirrup |
| **fc, fy, fyt** | Specified strengths |
| level, axis, frame_type, lam | `frame_type` can only be `SMF` (the default). `lam` is λ (1.0 by default) |
| w_dead, w_live, w_snow, sds, f_live | Unfactored line loads. wu = (1.2 + 0.2·SDS)·D + f_live·L + 0.2·S. `f_live` is 1.0, or 0.5 where 5.3.3 allows it. Without `sds` or `w_live`, the capacity shear is `NO DATA` |
| vg_left, vg_right | Factored gravity shear at each face, instead of line loads. It stays constant up to midspan, which covers a point load there |
| pu | Factored compression including earthquake effects; tension is negative. A blank counts as zero in 18.6.5.2, which is the safe side |
| bf, hf | Compression flange for positive moment |
| slab_as, slab_fy, slab_y | Slab steel within the effective width, and its distance from the top face |
| c1_left, c2_left, overhang_left (and `_right`) | Support size and the largest beam overhang beyond the column. Use 0 if the beam does not project |
| first_hoop_left, first_hoop_right | Distance from the support face to the first hoop |
| layer_gap | Clear distance between layers (25 mm by default) |

**bars.csv** — **span_id, face** (`top` or `bottom`), **n, db**, layer, x_start, x_end, y. Use one row per group; a layer can mix diameters. A blank `x_start` or `x_end` is the left or right face. Enter only the bars that are developed at the sections where they count: for example, a bar that barely passes the face of the support should not count there.

**stirrups.csv** — **span_id, db, legs, s**, x_start, x_end, closed (`yes` for hoops or closed stirrups per 18.6.4.3). Zones cannot overlap. A stretch without a zone counts as having no stirrups.

**demands.csv** (optional) — **span_id, x**, mu_pos, mu_neg, vu. These are factored magnitudes. Without them, the checks against analysis are `NO DATA`.

## How it works

- **Mpr** comes from strain compatibility with 1.25·fy, so the stress block also grows. It is not 1.25·Mn.
- **Each sway direction pairs its own moments:** Mpr⁻ at one face and Mpr⁺ at the other. The larger pair is never added to gravity at both faces.
- **Shear is checked in pieces** split at the stirrup zones, the ends of 2h and midspan. Each piece uses the smaller d of the two faces, because the moment can have either sign.
- **Bars count in full from end to end.** Development is not checked yet.

The provision behind each formula and the two misprints found in the SI edition are in [docs/code_basis.md](docs/code_basis.md).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The expected values come from closed-form solutions written in the tests, not from the engine. Examples and tests use generic beams, never project data.

## License

[GNU Affero General Public License v3.0](LICENSE)
