# RC Beam Checker

ACI 318-25 checks for reinforced concrete beams, **span by span**, using the actual bars and stirrup zones.

It complements [rc-column-checker](https://github.com/JosePovedaHinojosa/rc-column-checker), which stores one beam section per column face and therefore has no span, no stirrup zones and no beam shear check.

**Version 0.3.0 covers special (SMF), intermediate (IMF) and ordinary (OMF) moment frames and beams outside the seismic system.** It runs as a web app or from the command line, reads the beam forces exported by ETABS and writes PDF reports.

> This tool supports an engineering review. It does not replace the judgment of the engineer of record. Check the input, the assumptions and the list of what is not checked.

## What it checks

| Group | Checks | ACI 318-25 |
|---|---|---|
| Capacity design shear | Ve from Mpr (SMF, GRAVITY) or Mn (IMF) in both sway directions plus Vg, Vc = 0 within 2h, D/C in **every stirrup zone**, section limit, spacing that would work | 18.4.2.3, 18.6.5, 22.5 |
| Shear from analysis | φVn against Vu at each given section | 9.5, 22.5 |
| Flexure | φMn⁺ and φMn⁻ against Mu at each given section, with compression steel, a T flange and **only the developed part of each bar** | 9.5, 9.7.3.3, 22.2, 22.3, 25.4 |
| Longitudinal steel | Minimum and maximum steel, two continuous bars, tension-controlled sections, Mn⁺ against Mn⁻ at each face, Mn along the span, ¼ of the bottom bars (IMF, OMF) | 9.3.3, 9.6.1, 18.3.2, 18.4.2, 18.6.3 |
| Stirrups | Spacing, first hoop, closed hoops within 2h, minimum area, spacing along the span and across the width, seismic hooks outside 2h | 9.6.3, 9.7.6.2, 18.4.2, 18.6.4 |
| Lap splices | Length, bar size and, in SMF, position outside 2h and the joint, and hoops along the splice | 18.6.3.3, 25.5 |
| Supports | SMF: hooks and straight bars in the joint, far face of the core, joint depth for bars that pass through. IMF and OMF: bottom bars developed for 1.25·fy | 18.3.2, 18.4.2.1, 18.8.2, 18.8.5, 25.4 |
| Bar layout | Clear spacing, spacing between layers, crack control, skin steel | 9.7.2.3, 24.3, 25.2 |
| Geometry and materials | SMF: clear span, width and beam overhang. All: deep beam warning, limits on f'c, fy and fyt | 9.9, 18.6.2, 19.2.1, 20.2.2.4 |

### Frame types

| `frame_type` | Use |
|---|---|
| `SMF`, `IMF`, `OMF` | Special, intermediate and ordinary moment frames |
| `GRAVITY` | Outside the seismic system, when the actions from the design displacement exceed the design strength or were not calculated (18.14.3.3) |
| `GRAVITY_ELASTIC` | Outside the seismic system, when those actions were checked and do not exceed the design strength (18.14.3.2). The tool does not check this condition |

**Not checked yet:** lateral support of alternate bars (25.7.2.3); cut-offs in tension zones (9.7.3.5) and 9.7.3.8; structural integrity (9.7.7); mechanical and welded splices; hook dimensions (25.3); straight bars outside the joint core (18.8.5.4); concentrated loads within 2h; torsion; deflection; beams with high axial load. Every run prints this list. For a span with a high Pu, the results also show `NO DATA` (except in OMF). With fy ≥ 550 MPa they do too, because the Ktr that 25.4.2.2 requires is not calculated.

## Statuses

- **OK**, **NG**: the check was done. A ratio above 1 never complies, whatever the check.
- **NO DATA**: an input is missing, or the input cannot prove either result. This is never reported as OK.
- **WARN**: something to review, such as a possible deep beam.

A span is **NG** if any check is NG, **INCOMPLETE** if data is missing, and **OK** only if every check is complete. **ERROR** means that the input of the span is inconsistent; the other spans are still checked.

## Web app

```bash
pip install -r requirements.txt
streamlit run app.py
```

- **Input:** the CSV files described below, or the example. The ETABS forces are optional (see below).
- **Spans:** a table of every span with its status, governing check and shear D/C, filtered by level, axis, status or failing check.
- **Selected span:** every check with its provision, demand, capacity and ratio, and three figures. The elevation shows the bars with their ends, the stirrup zones, the lap splices and the 2h regions. The shear figure compares Ve with φVn in each stirrup zone, and the flexure figure shows φMn with the developed steel against Mu.
- **Downloads:** results.csv, summary.csv, a summary PDF, the PDF of one span or of the filtered spans, and, with ETABS forces, the demands and spans files that were built from them.

The checks run once per set of files and options. With 450 spans, the first run takes a few seconds; after that, filters and spans change at once.

## Forces from ETABS

Export the table **Element Forces - Beams** as CSV or XLSX, or copy it from Excel. A **map** file links each ETABS beam to a span:

| Column | Meaning |
|---|---|
| **span_id, story** | The span, and the ETABS story of the beam |
| **beam** or **unique_name** | The ETABS label or unique name of the beam object |
| face_station | ETABS station of the left support face, in the length unit of the table. Blank: half of `c1_left`, because ETABS stations start at the joint. If a span is split into two objects, use one row per object; the second has a negative value, which places it inside the span |
| reverse | `yes` if the ETABS i-end is at the right face of the span |

- **Design combinations** give the envelope of Mu⁺, Mu⁻ and Vu at every station inside the span. **Combinations with E doubled** give `vu_2e` for IMF beams (18.4.2.3(b)).
- **The gravity combination** gives Vg at each face, interpolated between stations, and replaces the line loads of those spans. For SMF it should be (1.2 + 0.2 SDS) D + f L.
- **Units** are read from the units row of the export (kN-m, tonf-m, kgf-cm, N-mm, kip-ft or kip-in), or chosen.
- **Sign of M3:** positive M3 is taken as positive moment (bottom in tension), the ETABS convention for a beam with its local axis 2 up. Under gravity, the end moments should be negative; the import warns if most of them are not. There is an option to reverse the sign.

From the command line:

```bash
python main.py --spans spans.csv --bars bars.csv --stirrups stirrups.csv --etabs forces.xlsx --etabs-map map.csv \
    --gravity-combo "GRAV" --e2-combos "2E1,2E2" --pdf --pdf-spans ng --outdir out
```

Without `--design-combos`, every combination except the gravity and E-doubled ones is used. The run also writes `demands_etabs.csv` and `spans_etabs.csv`. The example folder has an ETABS table (`etabs_forces.csv`) and its map, made with closed-form values: with them, Vg at the faces is 189 kN, the same as from the line loads.

## Quick start

Python 3.11. The checks need only the standard library; the app, the figures and the PDF reports need the packages in `requirements.txt`.

```bash
cd examples/smf_two_spans
python ../../main.py --spans spans.csv --bars bars.csv --stirrups stirrups.csv --demands demands.csv --splices splices.csv --outdir out
```

The example has one span that complies (B1) and one that does not (B2). The run writes `results.csv`, with one row per check, and `summary.csv`, with one row per span.

| Option | Meaning |
|---|---|
| `--units kgf-cm` | Read and write cm, cm², kgf/cm², tf, tf·m and tf/m. The default is `si`: mm, mm², MPa, kN, kN·m and kN/m. Diameters are always in mm, and locations and messages in mm and kN/m |
| `--slab-in-mpr` | Include the slab steel (`slab_as`) in Mpr⁻. Off by default; the summary shows which was used |
| `--max-bar-length 12000` | Warn about bars whose `length` is longer than the stock length. Always in mm |
| `--no-compression-steel` | Ignore the compression steel in Mn and Mpr, as in hand calculations |
| `--pdf`, `--pdf-spans ng` | Write `summary.pdf`, and `spans.pdf` with the detailed report of the NG spans (or `all`, or a list of span ids) |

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
| level, axis, frame_type, lam | `frame_type` is one of the types above (`SMF` by default). `lam` is λ (1.0 by default) |
| w_dead, w_live, w_snow, sds, f_live | Unfactored line loads. wu = (1.2 + 0.2·SDS)·D + f_live·L + 0.2·S. `f_live` is 1.0, or 0.5 where 5.3.3 allows it. Without `sds` or `w_live`, the capacity shear is `NO DATA` |
| vg_left, vg_right | Factored gravity shear at each face, instead of line loads. It stays constant up to midspan, which covers a point load there |
| pu | Factored compression including earthquake effects; tension is negative. A blank counts as zero in 18.6.5.2, which is the safe side |
| bf, hf | Compression flange for positive moment |
| slab_as, slab_fy, slab_y | Slab steel within the effective width, and its distance from the top face |
| c1_left, c2_left, overhang_left (and `_right`) | Support size and the largest beam overhang beyond the column. Use 0 if the beam does not project |
| first_hoop_left, first_hoop_right | Distance from the support face to the first hoop |
| layer_gap | Clear distance between layers (25 mm by default) |
| core_cover_left, core_cover_right | Distance from the far column face to the joint core |
| d_agg | Nominal maximum aggregate size, always in mm |
| skin_spacing | Vertical spacing of the skin steel, for h > 900 mm |

**bars.csv** — **span_id, face** (`top` or `bottom`), **n, db**, layer, x_start, x_end, y, start, embed_start, end, embed_end, length. Use one row per group; a layer can mix diameters. A blank `x_start` or `x_end` is the left or right face.

- `start` and `end` describe a bar that reaches that support: `hook`, `straight` or `through`. `embed_start` and `embed_end` are the lengths beyond the support face (for a hook, to its outside edge).
- `length` is the total bar length, only used by `--max-bar-length`.
- Bars that end inside the span are straight cut-offs, at `x_start` or `x_end`.

**stirrups.csv** — **span_id, db, legs, s**, x_start, x_end, closed (`yes` for hoops or closed stirrups per 18.6.4.3), seismic_hooks (`yes` if both ends have them), leg_spacing (largest distance between legs across the width). Zones cannot overlap. A stretch without a zone counts as having no stirrups.

**demands.csv** (optional) — **span_id, x**, mu_pos, mu_neg, vu, vu_2e. These are factored magnitudes. `vu_2e` is the shear with E doubled, for IMF (18.4.2.3(b)). Without demands, the checks against analysis are `NO DATA`. Give enough sections to follow the shear diagram: the stirrup limits of OMF, IMF and GRAVITY_ELASTIC beams use the sections on both sides of each stretch.

**splices.csv** (optional) — **span_id, face, db, x_start, x_end**, layer, class_a. A lap splice goes from the start of one bar to the end of the other, within 10 mm. `db` is the larger diameter. `class_a` declares that both conditions for Class A are met; the default is Class B. **Declare every splice:** undeclared lapped bars count as separate bars, which can give a false NG in `bar_spacing`.

Files for version 0.1.0 still work, but the new checks need data that they do not have, so their spans are `INCOMPLETE` at best.

## How it works

- **Mpr** comes from strain compatibility with 1.25·fy, so the stress block also grows. It is not 1.25·Mn.
- **Each sway direction pairs its own moments:** Mpr⁻ at one face and Mpr⁺ at the other. The larger pair is never added to gravity at both faces.
- **Shear is checked in pieces** split at the stirrup zones, the ends of 2h and midspan. Each piece uses the smaller d of the two faces, because the moment can have either sign.
- **Development:** each bar counts with the share of fy that it develops at the section, from its weaker end. In the check against Mu, it does not count within max(d, 12·db) of a cut-off (9.7.3.3), except at a declared splice. Mpr, and the strengths that set a requirement, always count every bar in full, so poor anchorage never lowers a demand. An end at a support without data counts in full and is reported as `NO DATA`.
- **Straight bars** use the shorter length of Table 25.4.2.3 and Eq. (25.4.2.4a) with Ktr = 0. A splice is NG only if it is too short even with the largest confinement term (2.5). Between both lengths it is `NO DATA`, because the result depends on Ktr and the real bar positions.
- **Bars are spread evenly across the width**, which is the most favorable layout. Check the real one. If lapped bars only fit one over the other, the result is `NO DATA`.
- **Shear known only at some sections** (OMF, GRAVITY_ELASTIC and `vu_2e`): a stretch needs a section on each side to be OK. A section inside it can prove that it is NG. Otherwise the result is `NO DATA`.

The provision behind each formula and the misprints found in the SI edition are in [docs/code_basis.md](docs/code_basis.md).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The expected values come from closed-form solutions written in the tests, not from the engine. Examples and tests use generic beams, never project data.

## License

[GNU Affero General Public License v3.0](LICENSE)
