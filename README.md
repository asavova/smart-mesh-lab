# Smart Mesh Lab

Offline desktop property viewer for Z-Wave installation planning. This version imports and inspects 2D house plans. It does not yet model radio propagation, devices or mesh routes.

## Run

From the repository root, using Python 3.10 or later:

```sh
python -m pip install -e ".[test]"
python -m smart_mesh
```

Open another property with **Open Plan**, or start directly with:

```sh
python -m smart_mesh examples/three_storey.dxf
```

Scroll to zoom, middle-drag to pan, click a wall to inspect it, and use **Fit Plan** to reset the camera. Floor tabs share the same camera and coordinate system. Opening a new property resets the camera and selection. There is no network access at runtime.

## DXF convention

One ASCII DXF (R2000) is one property. Modelspace coordinates use metres ($INSUNITS = 6), positive Y north, a shared XY origin and Z = 0. Floors are contiguous, numbered 1–3, and indicated by a layer prefix rather than geometric offsets. Layers are case-insensitive.

| Layer | Entities | Purpose |
| --- | --- | --- |
| F1_WALL_BRICK_EXTERIOR_W300_H2800 | LINE | Brick exterior wall, 300 mm thick and 2800 mm tall |
| F1_WALL_CONCRETE_STRUCTURAL_W200_H2800 | LINE | Concrete structural wall |
| F1_WALL_DRYWALL_PARTITION_W125_H2800 | LINE | Drywall partition |
| F1_LEVEL_Z0_H2800_S200 | POINT at (0,0) | Elevation, clear height, slab above in mm |
| F1_DIMENSION | LINE, TEXT | Display-only dimensions and scale |
| F1_WINDOW | LINE | Display-only window symbols |
| F1_DOOR | LINE, ARC | Display-only door leaf and swing |
| F1_LABEL | TEXT | Display-only room labels |
| F1_FURNITURE | LINE | Display-only furniture |
| F1_YARD | LINE | Display-only yard outline |
| F1_GATE | LINE | Display-only gate |
| F1_STAIR | POINT | Shared staircase reference coordinate |
| F1_STAIR_DRAW | LINE | Display-only staircase lines |

Use F2_ or F3_ for upper floors except yard/gate (Floor 1 only). Wall layers encode material, type (EXTERIOR, STRUCTURAL or PARTITION), thickness W and height H in millimetres. Level metadata gives Z elevation, H clear height and S slab thickness above. Legacy material-only layers remain readable with assumed widths and 2.8 m height, marked in the inspector. Each physical wall is represented by a single centreline, split into segments at open doorways. Do not draw the wall edges as additional walls. Walls use metre-scale solid footprints. Window symbols are illustrative only; the physical wall behind them stays continuous. Only wall layers form wall geometry; door swings, furniture, labels, yard and gate do not. Stair points are geometry references, not walls. Multi-storey plans require at least one exactly aligned stair point on all floors. Layer 0 is ignored. Other unsupported layers or entity types are rejected; arbitrary CAD drawings, block inserts, polylines, rotated text and non-XY geometry are outside the supported convention.

The original illustrative residential plans are `examples/single_storey.dxf` (12 × 8 m house with a back door, yard and gate) and `examples/three_storey.dxf` (three aligned floors and a yard). In the single-storey plan, the south brick wall is 12 m long and the rear opening spans X=8–9 at Y=8. The shared staircase point in the three-storey example is (8, 5) metres. The three-storey property is 14 × 10 m with different layouts per floor, elevations 0, 3 and 6 m, clear height 2.8 m and assumed 200 mm slabs. These are sample design dimensions, not surveyed or certified construction drawings.

## Tests

```sh
python -m pytest -q
```

The Qt interaction tests use the offscreen platform and require PySide6; importer tests require ezdxf. Tests exercise material and length, door openings, aligned stairs, document replacement, camera retention, clicking and selection. 

## Source layout

- `smart_mesh/geometry.py`: immutable building and display geometry, lengths and coordinate queries.
- `smart_mesh/importer.py`: supported DXF decoding and validation.
- `smart_mesh/view.py`: scene rendering and camera interaction.
- `smart_mesh/window.py`: document lifecycle, floor tabs and inspector.

The scene is rendered directly from the property model, not from a separate drawing representation.
