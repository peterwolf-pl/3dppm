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
