# 3DPPM / 3D Printing Plate Maker

Local relief plate generator for resin printers, with an ELEGOO Jupiter 2 build envelope (302 × 162 mm XY). MVP, not production-qualified.

## Run on macOS

```sh
brew install cairo
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:8765` in a browser. No cloud service needed. If CairoSVG cannot find Cairo, set `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib:/usr/local/lib` before launching. Run tests with `pip install pytest trimesh` and `pytest -q`.

## Geometry invariant

All ink-bearing top vertices have exactly the same Z = base + maximum relief. The shoulders slope outwards toward the base. Adaptive mode estimates local stroke width using the medial axis, computes a target depth `min(max_relief, max(min_relief, ratio * local_width))`, then raises the local nonprinting support using a continuous envelope of shallower slopes. A narrow stroke is never lowered. Shoulders from neighbouring features can merge; the available ink clearance must be evaluated using actual impressions.

## Features

- SVG and first page of PDF, rasterized at the chosen physical sampling resolution; PNG, JPG, TIFF, WebP, BMP.
- Physical size and border, threshold, optional mirror (on by default for artwork), AM halftone circle/square/diamond/line, pitch in mm, angle, optional dot diameter/width cap. Pitch is 25.4/LPI. Dot shape and grayscale coverage are approximate; circular dots merge at high coverage.
- Base, maximum relief, shoulder angle measured from the plate plane, local support angle, adaptive stroke-to-relief ratio.
- Printing mask, height map and cross-section preview. Binary STL and standard millimeter-unit 3MF exports. STL must be imported as millimeters.
- Limit: 4 million grid nodes. Large high-resolution plates need a future tiled or adaptive distance-field engine. SVG/PDF are sampled, not exact vector CAD. Tiny details or narrow gaps can vanish or change size; the useful minimum is experimentally determined. No direct printer file output, no exposure/anti-aliasing or XY cure compensation yet.

## Calibration 48 × 30 mm

With base 1.5 mm and maximum relief 1.0 mm: common printing Z = 2.5 mm. Top to bottom (viewed from printing side, nonmirrored calibration) relief depths: 0.25, 0.50, 0.75, 1.00 mm. Each row repeats left to right nine nominal line widths in mm: 0.04, 0.06, 0.08, 0.10, 0.16, 0.20, 0.30, 0.50, 0.80. Then three groups of four raster patches: circle, square, diamond, each with nominal point widths 0.08, 0.12, 0.20, 0.36 mm, pitch 0.64 mm. The diamond width is corner-to-corner. Sampling may change the realized sizes.

First use adaptation OFF to isolate nominal relief depth. Repeat with adaptation ON to evaluate raised local supports. The top plane must remain constant in both tests. Record resin, orientation, exposure, layer height, washing, post-cure, line/dot dimensions before/after, inking, impression and durability. Supports must never contact the printing face; use the slicer to evaluate orientation, flatness, peel forces, and exposure. Follow resin manufacturer's handling and curing instructions. Do not assume the nominal LCD pixel pitch guarantees a printable minimum.


## Press calibration presets (v0.3)

Choose **Arkusz drukarski / pełny** (96 × 60 mm, 0.04 mm default) or one of four 48 × 30 mm modules (0.02 mm default):
- Sans and serif typography: Regular and Bold, every integer size 2–13 PostScript points (1 pt = 25.4/72 mm). Positive Ag and reverse e in the same point size. Uses installed scalable DejaVu, Liberation, Arial or Times New Roman fonts; actual family is printed in the heading. Install the same fonts on all systems for repeatable comparison.
- Lines and relief: nominal positive vertical, horizontal and 45° rules and reverse rules 0.02–0.80 mm, dots and reverse holes 0.04–0.80 mm. Four repeated targets at 25/50/75/100% of the maximum relief, raised from below.
- Raster: stepped 0–100% coverage at 10% intervals and continuous ramps, circle/square/diamond/line at 50 LPI/45°. Nine 50% circle patches at 35/50/65 LPI × 0/15/45°, plus radial gradient.
- Mirror on by default for press targets, including their labels and matching relief fields. Turn off to inspect the readable artwork before printing.
- All targets use the same generator, full mesh viewer, STL and 3MF exporters. All ink nodes have common Z. Very narrow features can be undersampled or have zero-area tops; check the diagnostic and print the individual modules to evaluate the smallest features. Full sheet cannot use 0.02 mm with the current 4 million node limit.

First print with adaptation off, then repeat with adaptation on at otherwise identical settings. Compare actual impressions at the same inking and pressure. Nominal tones and dimensions are calibration targets, not guaranteed resin or press results.

## Local settings (v0.4)

The browser automatically stores the last form values in localStorage. Grid step and adaptation are remembered separately for each mode. The factory-reset button restores defaults. Settings are scoped to the browser profile and app origin; artwork uploads and generated meshes are not stored. Clearing browser site data removes the saved settings.


## CMYK plates (v0.5)

Choose **CMYK / cztery matryce**, upload artwork, select AM dot shape and pitch, and choose a channel for cross-section, exact mesh preview and single-plate export. Default screen angles in the impression are C 15°, M 75°, Y 0°, K 45°. Export all four in a ZIP with identical XY extents, a shared nominal printing Z and a manifest of parameters. Optional four shared crosshair marks enlarge the margin to at least 3 mm. Mirroring is applied after screening.

Native CMYK JPEG/TIFF channel values are retained with TAC 400%; PDF/SVG render to RGB (not native PDF separations or spot colors). RGB can be converted by a supplied CMYK output ICC profile, using embedded RGB profile or assumed sRGB and relative colorimetric intent. Without a target ICC, simple adjustable GCR is used. GCR has no effect on native/ICC CMYK. Optional TAC caps the sum of CMY+K by scaling CMY while retaining K. TAC is applied before screening; physical ink coverage requires measurement. An unused channel with marks disabled exports a flat blank base, not a fictional printing surface. The composite is an idealized binary-mask preview, not a color-accurate proof. ICC and source files must be selected again after reopening the app. All numeric controls and selected channel are saved locally.

The same current geometry/sampling limits apply to all plates; small dots, near-solid reverse holes, ink gain, paper stretch and press registration require physical calibration.


## Blind embossing / debossing (v0.6)

Open **Suchy tłok / matryca + patryca** in the header. Independent workspace and local settings. Import a black-on-white SVG, first PDF page or raster. The dark mask defines the mouth of the female recess. No ink halftoning or ink relief adaptation is applied.

The female cavity is built first from the requested depth, bevel (angle from XY), smooth transition length along XY, and minimum backing thickness. Narrow contours may not reach full depth; a diagnostic reports the reduced area. The male counter is then derived using a conservative normal-clearance envelope of the female depth profile, with nominal gap = measured paper caliper × compression percentage / 100 + additional allowance. Default compression 100%, allowance 0.03 mm are starting assumptions, not an industry tolerance or material model. Clearance is present at the shoulders as well as across flats; narrow elements can vanish on the counter. This is a sampled heightfield approximation, not an exact CAD normal offset or fiber-deformation simulation.

For an emboss viewed from above, the female die is mounted above the sheet, the male below; for deboss, swap their roles. Both export face-up, with the upper tool reflected in X so that turning it about Y makes the outlines match. Optional mirror reverses the intended design. Align backing outlines with the same XY extents. At nominal closure, backing-to-backing distance is female backing + specified depth + male backing + gap. Actual press setup must be calibrated rather than forcing closure to that dimension. Section preview shows both tools in assembly coordinates; the 3D viewer shows individual printable parts.

Export either tool as STL/3MF or both in a ZIP with dimensions and closure manifest. Downloads use the same local server mechanism as CMYK. Settings are independent of printing-plate settings. The 4-million-node limit still applies. Geometry tests include sampled normal gap, orientation, watertightness and both archive formats.

Production references:
- Labels & Labeling, The nature, use and manufacture of embossing dies and cylinders: matched male/female dies and substrate-dependent clearance.
- OWOSSO, Tips and Guidelines for Creating Your Custom Dies: clearance for paper, material and press pressure considerations.
- West Press, Letterpress basics: Embossing: artwork, bevels and blind embossing.
- Ditom, Photopolymer Plates for Embossing: matching profiles with more open female die depending on paper.

Measure actual caliper in mm; grammage alone does not specify caliper. Test on the intended stock with low force and safe guarding, inspect cracking and incomplete details, then adjust depth, bevel, clearance and rounding. Printed resin tooling has no established force rating or qualified service life; do not assume equivalence to brass, steel or industrial resin counters.


## Modular letterpress type tiles (v0.7)

Open **Czcionki modularne / Type Tiles**. Enter a set of Unicode characters, choose serif/sans Regular/Bold or upload a TTF/OTF font, and enter a physical PostScript point size (2–120 pt, 1 pt = 25.4/72 mm). Font glyphs are rendered at 100 samples/mm, then sampled onto the selected geometry grid. The font size is not shrunk to fit. Complex shaped scripts, ligatures and separate combining marks are outside this single-character workflow; the selected font must contain the requested glyphs.

The generator uses an 8 mm stud pitch and an outer body dimension of 8N − 0.2 mm. These nominal dimensions follow common LDraw/System conventions; the circular underside pockets are an independently designed, simplified attachment, not a copy of an official tile. Default body 3.2 mm, pocket diameter 4.9 mm, pocket depth 1.8 mm and entry bevel 0.12 mm are adjustable starting assumptions for resin fit testing. Alternatively generate a flat underside. All tiles share one row count and baseline within a generated type case. Width is individually quantized to the next sufficient number of columns based on the glyph bounding box, advance and minimum support margin. Rows/columns can be forced larger, but not smaller than required. This is modular spacing, not conventional proportional metal type spacing or kerning.

Mirrored printing faces all share nominal Z = body + relief. Adaptive supports remain below the face. Spaces generate a blank tile. The archive contains one file per distinct character and a manifest with required quantity, codepoint, tile size, baseline and settings. Print copies according to the manifest. The same 4-million-node limit applies to each tile. Settings persist separately from other modules; uploaded font files must be selected again. Test actual socket fit and type height after curing and assembly, and do not assume resin tiles are qualified for press loading. No affiliation with LEGO.

Dimensions references: Brick Builder's Handbook, Introduction to the LEGO System; LDraw unit conventions (20 LDU per stud pitch, about 8 mm).


### Type tile underside options (v0.7.1)

- **Pełny korpus / osobne gniazda** (socket): unchanged solid body with individual circular pockets.
- **Wydrążony / ścianki i tuleje** (hollow): open shell with perimeter walls and stud-contact ribs, solid inter-stud posts in single-row/column tiles, and open-centred interstitial tubes for tiles at least 2 × 2. Interior cavity depth uses the existing socket-depth setting. The default 3.2 mm body and 1.8 mm cavity leave a 1.4 mm roof; the minimum permitted roof thickness is 0.8 mm. Adjustable nominal wall thickness (1 mm), rib width (0.85 mm), tube wall (0.85 mm), stud clearance diameter (4.9 mm), and entry bevel. The mesh remains closed even though the underside cavity is open to the exterior.
- **Płaski / do przyklejenia** (flat): solid flat underside.

Hollow is an independent parametric, resin-oriented interpretation of stud/tube coupling, not a dimensionally exact reproduction of an original mould. Some original tile variants have no central post, and the original removal groove is not modelled. References: LDraw file format specification and part models 3069b (1 × 2) and 3068b (2 × 2). The LDraw plate height and pitch are 8 and 20 LDU respectively (nominally 3.2 and 8 mm). The physical clutch fit, roof deflection and resin strength require test prints; use the full-body version where greater rigidity is necessary. A direct underside view is available in the type tile 3D viewer. All underside choices retain identical body dimensions, glyph masks and printing Z.


### Installed fonts (v0.7.2)

In Type Tiles, choose **Źródło fontu → Zainstalowany na komputerze**, search the catalogue, and select a family and face. On macOS, the catalogue combines CoreText registered font URLs with standard system and user font folders; Linux uses standard folders and fontconfig if present. Windows font folders are also scanned. Supported scalable files include TTF, OTF, TTC/OTC collections, and readable DFONT suitcases. The generator loads the actual selected face/index through FreeType/Pillow at the requested physical point size, not a browser font substitute. Inaccessible or incompatible faces are omitted. Installed fonts are those of the machine running the Python backend, not a remote browser's device. The source and face selection are remembered locally. Refresh the catalogue after installing fonts. Font files are neither downloaded to the browser nor exposed by path; the API accepts only catalogue IDs. Variable font axes are not individually editable. The built-in font and uploaded TTF/OTF modes remain available.
