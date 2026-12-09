# Smart Mesh Lab

Offline desktop property viewer for Z-Wave installation planning. This version imports dimensioned 2D house plans, supports virtual device installation and estimates classic Z-Wave mesh routes.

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

## Virtual installation

Choose a device from the left palette, then click the plan. Drag a device to move it; select it to rename, disable or remove it. Only one primary controller is allowed per Home ID. Secondary controllers may be placed. All floors share one device list. Positions are metres in building coordinates. Open Plan replaces the current installation; installations are in-memory only in this version. Use Test Connection to display a route; clicking a route row jumps to that device's floor. The tested target remains active while other devices are edited.

Example networks: open Gate sensor — move the plug, test the unreachable gate sensor, drag the plug to (8.5, 7.5) or use Move plug to back door, then disable it. Open Three-storey — upstairs route to see a top-floor sensor connected via the landing repeater.

## Estimated mesh model

This is an illustrative engineering approximation, not measured RF performance or a validated Z-Wave propagation model. Constants are in smart_mesh/network.py: 20 log10(distance / 1 m), a 27 dB relative budget, wall loss proportional to thickness (brick 8, concrete 12, drywall 5, wood 4 dB per 250 mm), and 10 dB per 200 mm slab. Device heights default to 1 m, bounded by half the floor clear height. Each wall's 3D footprint is intersected once; door gaps avoid wall loss. Slabs are assumed concrete and continuous between storeys; staircase voids and window glazing are not yet physical obstacles/openings. No protocol timing, interference, antenna calibration or real device database is included. Only enabled plugs and repeaters forward. Routes use at most four intermediate repeaters; fewest hops first, then strongest weakest margin, then stable device-ID order. All calculations are offline and deterministic.

## Physical RF mode (not field validated)

The desktop starts in Physical RF mode. The original demonstration examples explicitly select Legacy demonstration so historical reachability assertions are not misrepresented as RF measurements. Switch modes to compare. The physical model uses 868.4 MHz, free-space loss, complex dielectric transmission, finite wall geometry, first-order specular wall reflection and optional coherent field combination. Default power averaging includes an explicit fade reserve. The interference field is received co-channel power, added to integrated noise; not MAC collision simulation. Device identity does not determine RF parameters: generic settings remain assumptions.

Sources: ITU-R P.2040-4 (2025), table 3 and section 2.2.2: https://www.itu.int/rec/R-REC-P.2040-4-202509-I/en ; concrete, brick and plasterboard fits start at 1 GHz and are extrapolated at 868 MHz. ETSI TR 102 886 v1.1.1 table B.4: https://www.etsi.org/deliver/etsi_tr/102800_102899/102886/01.01.01_60/tr_102886v010101p.pdf ; 18 dB illustrative fading reserve. Silicon Labs ZGM130S typical 40 kbps sensitivity -101.5 dBm; conducted module specification, not end-device sensitivity. See https://www.silabs.com/wireless/z-wave . ITU-T G.9959: https://www.itu.int/rec/T-REC-G.9959 . Original PDFs are not redistributed. Slab envelopes are rectangular and continuous; real apertures, reinforced concrete grids, diffraction, diffuse scattering, antenna patterns, multi-bounce and protocol traffic timing are not implemented. Synthetic DXFs are not surveyed properties.

## Offline device catalog

The bundled Z-Wave JS configuration subset is preserved with its MIT license and pinned revision in data/zwave-js. To import the full catalog, obtain a local checkout of https://github.com/zwave-js/zwave-js at revision 0f4818b6e8e7dc5c7549c7699e5a96c167c49afd and select packages/config/config/devices with Import Z-Wave JS catalog. Identity and firmware data are read offline; templates, regions and actual RF parameters are not inferred. Product selection is descriptive only and does not change generic radio settings. Keep the upstream LICENSE with redistributed data.

## Independent measurements

Run python -m smart_mesh.validation PLAN.dxf MEASUREMENTS.csv --tx-dbm 0 --antenna-gain-db -3 . CSV columns: tx_x,tx_y,tx_z,rx_x,rx_y,rx_z,rssi_dbm, in metres in the shared building frame. The evaluator reports bias, MAE and RMSE and rejects empty inputs. No measured file is bundled; use independent held-out measurements. Swiss Dwellings (CC BY 4.0, https://archilyse.standfest.science/swiss-dwellings) is a candidate source of real metric geometry, but not imported and not a radio survey.

## Linux and local browser

Desktop remains available with python -m smart_mesh. Browser uses the identical Python RF and mesh engine and a TypeScript Canvas client, without a remote backend. From the repository root:

```sh
npm --prefix web install
npm --prefix web run build
python -m smart_mesh.browser
```

Open http://127.0.0.1:8765 . Node is needed only to build; Python serves all local assets. Use --catalog PATH to import a full local Z-Wave JS devices directory. Browser supports DXF upload, device placement and dragging, floor navigation, inspection, catalog identity, route calculation and both legacy examples. Browser layout is in memory only. First install requires internet, runtime does not.

## Survey-derived property

Open examples/matsell_cottage.dxf, or select Matsell Cottage in the browser example menu. This simplified two-level model is transcribed from the Historic American Buildings Survey IL-1184 (https://tile.loc.gov/storage-services/master/pnp/habshaer/il/il0700/il0717/data/il0717data.pdf, printed pages 6–10 and 13–14). The adjacent source JSON distinguishes reported dimensions and materials from estimates. This is not a survey-grade reconstruction: wall centreline locations are approximate and the loft roof slopes are simplified. The original drawing and narrative have a six-inch overall-length discrepancy; the drawing was used. Source: Library of Congress/HABS; federal survey public domain. The existing modern plans are still synthetic.

Optional physical slab geometry: F1_SLAB_WOOD (or CONCRETE, BRICK, DRYWALL) LINE diagonal from opposite corners defines the slab above Floor 1. F1_SLAB_VOID diagonal marks a rectangular stair opening; multiple voids are supported. The physical RF engine clips each ray to the slab and subtracts the union of void intervals. Without explicit geometry, a continuous rectangular concrete slab is assumed. The legacy model is unchanged.

The CI workflow downloads the pinned full upstream catalog, verifies the identity importer against it and publishes a downloadable zwave-js-full-catalog artifact with its MIT licence. Unzip and select packages/config/config/devices in the app. No runtime network access is required.

## Classic mesh product profiles and optimisation

Drag any placed controller, plug, repeater or sensor on its floor, including the controller. Select a model in the inspector. Documented European classic profiles include Aeotec Z-Stick 7 ZWA010-C (+4.8 dBm TX, -97.5 dBm RX), Aeotec ZW117 (-3.55 dBm TX, RX unknown), FIBARO FGDW-002 (+2 dBm published maximum, RX unknown), FGWP-102, FGMS-001 and HC2 (unknown RF values use explicit generic defaults). Source links and power type are stored in smart_mesh/profiles.py. The identities of other catalog products can be selected without claiming RF-specific data. Model mounting heights are editable engineering assumptions; the browser also permits explicit TX and RX overrides. All links require adequate margin in both directions for data and acknowledgement. These are classic mesh routes only; no Z-Wave Long Range mode.

The network overview shows every enabled non-controller node, including repeaters. Click a status row to display its route. Optimise network searches up to 36 candidate positions across enabled controllers and mains forwarding nodes, or use Optimise selected placement for one device. The search maximises reachable enabled nodes first, worst bidirectional route margin second, mean margin third, and lower hop count last. It proposes one relocation on the current floor and does not change anything until approved. It never relocates sensors or adds equipment. Limited to 16 installed nodes for the search; this is a bounded heuristic, not a proof of global optimality. Candidate points are in the indoor bounding rectangle, with clearance from walls and other devices; room polygons, outlets, cable access and mounting constraints must be checked by the installer. Existing legacy example networks remain demonstration scenarios; physical RF is the default for new properties.

Show all routed links draws the union of the active routes in blue; selected route is highlighted in green. Red/green node borders reflect estimated reachability. This is a route overlay, not an exhaustive neighbor graph. Multiple independent classic Home IDs are supported; route overlays respect membership.

## Classic protocol scope

See [protocol constraints and assumptions](docs/protocol.md). Minimum-equipment optimisation is deliberately deferred; see [design](docs/minimum-equipment.md). Existing relocation search remains available.

Traffic workload is a deterministic discrete-event approximation. See docs/protocol.md for scope, especially contention and retry assumptions.

Both UIs now allow separate Home IDs and primary/secondary controller placement, capability editing (series, rates, listening, forwarding, beaming and security metadata), and traffic simulation with an optional selected-node outage. Browser and desktop show the active routes for all networks. Device positions and membership are independent; Home ID changes are simulated re-inclusion, not actual radio inclusion. Browser assigns stable Node IDs within each Home ID while the property is open; reassignment simulates re-inclusion with a newly allocated Node ID. Legacy API payloads without Node IDs are allocated in stable client-ID order. Saving/reopening custom installations is not implemented.

Additional curated classic products include Aeotec Z-Stick 10 Pro (800), FIBARO Dimmer 2 (500), FIBARO Switch 2, Yale Keyless Connected (300 FLiRS) and Spirit thermostat (500 FLiRS). Select a model, then verify/edit its assumed capabilities; exact generation data is not available for every catalog entry.

The third example (Two independent Home IDs) demonstrates shared spectrum without cross-network relaying. Physical traffic uses RF-based carrier sensing and overlapping transmission SINR; legacy traffic serializes transmissions per channel. This is a simplified event model and not a certified MAC.

## Saving and reopening installations

Use **Save Project** / **Open Project** in the desktop toolbar or **Save project** / **Open project** in the browser header. Both use the same portable `.mesh.json` version 1 file. It embeds the normalized property geometry (including slabs/openings and display entities), device IDs and per-Home-ID node IDs, selected models/catalog identities, device capabilities and radio overrides, RF settings, empty networks, selected floor/device/route, network placement options and traffic workload preferences. No original DXF or running browser server is required to reopen. Desktop writes replace the destination atomically after validation; browser saves a downloaded file and opens local uploads. Invalid or unsupported versions are rejected before the active layout is replaced. Derived routes, health, traffic traces and zoom are recalculated or reset, not saved. Identity-only records outside the local catalog retain their key but require the corresponding catalog to show manufacturer metadata; the full catalog is not embedded. Limit: 8 MiB project file, three floors, 4096 total devices (232 per Home ID). See [file format](docs/project-format.md).


## Real device library

Both interfaces include **Download full catalogue** (one-time, explicit Internet download from the pinned Z-Wave JS revision) and a searchable **Choose real model** library. The application validates the expected 2,375 device records, retains the upstream MIT license and caches them under `full-catalog/`. Later launches automatically use that local directory; no network access is required after installation. If offline or a download fails, the bundled subset remains usable. Existing complete pinned checkouts are detected automatically; `--catalog PATH` and desktop manual import remain supported.

Choose the simulation role, search by manufacturer/model/description, and select the product before placing it. Curated profiles are filtered by their known modeled role. Other records are identity-only: manufacturer/product IDs and firmware are real, but the installer must confirm the role, hardware series, data rates, listening/forwarding capabilities and RF values against the product documentation. The full database is not a verified RF specification database. In physical RF mode the engine uses curated TX/RX values where documented, explicit user overrides, and clearly identified generic assumptions otherwise. Legacy demonstration mode uses illustrative attenuation budgets, not device-specific radio power.

The full catalogue's normalized identity index is cached locally so subsequent launches do not need to reparse thousands of JSON5 source files. A missing or unreadable index is rebuilt from the local source files.


The device library additionally filters documented hardware series (unknown catalogue entries stay unverified). Three curated EU models were added from manufacturer or Alliance records: Aeotec Range Extender 7 ZW189-C15 (700, always-on repeater), Aeotec Smart Switch 7 ZW175-C16 (500, always-on plug despite the product name), and Aeotec aërQ 8 ZWA057-C (800, sleeping reporting sensor in battery operation). Unknown exact TX/RX values remain explicitly unknown, not inferred from advertised range. The simulator models their classic EU mesh operation only.
