# Portable project format v1

A UTF-8 JSON object: format `smart-mesh-lab`, version 1, plan, devices, radio, view, next_id.

- plan: display-only source basename and normalized floors, wall centrelines/material/thickness/height/type, elevations, slab rectangles and openings, stairs, and typed line/arc/text display entities. Derived bounds/footprints are recomputed. Source files are never opened from JSON.
- devices: full device records, stable internal IDs, network and node IDs, role, positions/floors, model/catalog identity, enabled state, RF overrides and capabilities. next_id prevents reuse of previously allocated internal IDs.
- radio: full RadioSettings or null for legacy demo mode.
- view: empty and populated Home IDs, active network/floor/selection/route target, placement role, mesh overlay and workload preferences. Derived routes and event traces are not persisted.
- Catalog IDs refer to the application's catalog. Curated models resolve against this build's profiles; identity-only records absent from the local catalog retain their key. The file does not embed or copy external catalog databases.

Validation rejects unknown versions, duplicate JSON keys, non-finite numeric values, invalid geometry, out-of-bounds placements, conflicting Home/Node IDs, inconsistent profile identities and invalid selections. 8 MiB size cap and bounded geometry counts. The format is not a DXF exporter, real controller NVM backup, or encrypted storage. Save before closing; no autosave or unsaved-change prompts. Browser open uses a fresh in-memory plan key; desktop writes use a same-directory temporary file and atomic replacement.

Connectivity refreshes update computed network health and routes without overwriting uncommitted inspector fields. The browser test exercises a delayed response while editing a device name before saving.
