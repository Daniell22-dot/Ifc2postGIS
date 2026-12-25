# ifc2postgis Change Log

## Version 0.2.2 (unreleased)

- **Per-space room classification**: Added `space_types.py` (synced across canonical package, plugin core, and installer) with keyword detection for washrooms/restrooms, corridors, offices, classrooms/lectures, conference/meeting rooms, lobbies, and storage/utilities. `process_ifc` now resolves each `IfcSpace` independently from its IFC `RoomType`, `Name` / `LongName` / `ObjectType`, an optional per-space override map, and a fallback room type; existing IFC `AssetTag` values are no longer overwritten.
- **QGIS dialog**: Replaced the building-wide `Room Type`, `Asset Tag`, and `Is Corridor` controls with an optional `Building / Import Tag` and a collapsible-style `Space Classification` group containing `Auto-detect room types from IFC`, a `Default room type if unknown` dropdown, and a `Scan Rooms` review table (`IFC Space Name` -> editable `Mapped Room Type`). Scanning runs automatically when an IFC file is selected.
- **Zoning**: `analyze_spaces` now reports per-space inferred room types, unique label mappings for the review table, and room-type statistics consistent with PostGIS output.

## Version 0.2.3 (unreleased)

- **Semantic persistence**: parser now stores psets, materials, classifications, placement, CRS provenance (`source_crs`, `target_srid`, `transform_json`) in enriched `ifc_space`, `ifc_mesh`, `ifc_pointcloud` columns plus new `ifc_elements`, `facility_assets`, `ifc_rel_space_boundary`, `ifc_element_relation`, and `ifc_import_metadata` tables (via `database.py` migration and `bulk_insert_records`).
- **Georeferencing provenance**: dialog `run_conversion` passes a `transform_json` record capturing CRS mode (`direct` / `user_georeference`), source/target SRID, classification mode, import tag, and optional user `RigidTransform` values (`dx`, `dy`, `dz`, `rotation`, `scale`, `pivot`) into `process_ifc`, enabling downstream CRS reprojection and audit.
- **Relationships**: new `ifc_rel_space_boundary` and `ifc_element_relation` tables populated from IFC aggregate and void/fill relations; `extract_element_relations` and `extract_space_boundaries` helpers in `semantics.py`.
- **Docs/schema.md**: Updated table definitions to include the new semantic columns (`room_type`, `asset_tag`, `properties`, `material`, `object_type`, `tag`, `room_global_id`, `parent_global_id`, `classification_code`, `is_room_type_override`) and eleven total tables.
- **Tests**: `tests/test_semantics.py` (73 tests) validates `extract_semantics`, `find_storey_global_id`, `extract_element_relations_and_space_boundaries`, and the full `process_ifc` persistence pipeline with mocked PostgreSQL, including CRS map conversion, pset/material/classification preservation, and space‑boundary / relation extraction.
- **QGIS dialog**: Updated `tests/test_qgis_dialog.py` and `tests/test_qgis_plugin.py` to assert the new `transform_json` fields and `process_ifc` signature addition `"transform_json"`.

## Version 0.2.1 (unreleased)

### Core (ifc2postgis/database.py)

- **WKT transforms**: Replaced `_apply_rotation` with `_transform_wkt` that correctly rotates all coordinate triples/pairs in `POINT`, `MULTIPOINT`, `MULTIPOLYGON`, etc., preserving Z values. Previous version dropped Z values on `MULTIPOINT Z` and inserted stray parentheses.
- **`get_transform_function`**: Now uses pyproj to build a CRS pipeline when `from_srid != to_srid`, raising `RuntimeError` with a clear message if pyproj is unavailable. Plugin `requirements.txt` updated to include `pyproj`.
- **`insert_site`**: Removed reference to nonexistent `asset_tag` column; now only `global_id`/`name`.
- **`insert_facility_assets`**: Fixed duplicate `geom` column in INSERT statement.
- **`create_schema`**: Removed duplicate `CREATE SCHEMA IF NOT EXISTS` block and unused `transform` variable.
- **New unit tests** in `tests/test_database.py` verify rotation/Z‑preservation, WKT stripping, identity functions, CRS reprojection with mocked pyproj, and column consistency.

### Plugin source tree

- **`ifc2postgis_qgis/ifc2postgis/core/`** synced with canonical root `ifc2postgis/` (now contains `transform.py`, `cli.py`, `database.py`, `parser.py`, `__init__.py`). Direct import of `ifc2postgis.core.transform.RigidTransform` works without the zip builder.
- **Stale nested copies removed**: `ifc2postgis_qgis/ifc2postgis/ifc2postgis/`, `ifc2postgis_qgis/ifc2postgis_qgis/`, `ifc2postgis_qgis/temp_final/`, `ifc2postgis_qgis/temp_verify2/`.
- **`installer/ifc2postgis/`** synced with canonical files.
- **`tests/test_qgis_plugin.py`** updated: removed `"core"` from ignore list; added `test_plugin_core_matches_dialog_usage()` that checks `process_ifc` signature and `RigidTransform` importability.
- **`fix_zip.py`** enhanced with version checks, absolute‑import detection, and credential‑leakage scanning.

### QGIS dialog (`dialog.py`, `zoning.py`, new test file)

- **Async conversion**: `run_conversion` now launches a `_ConversionWorker` QThread so the GUI does not freeze on large IFC files. Signals (`succeeded`, `failed`) dispatch to `_on_conversion_succeeded` / `_on_conversion_failed`, which re‑enable buttons, show QMessageBox, load layers, and run room analysis if requested.
- **Georeferencing CRS mapping**: `_geo_map_point` converts canvas‑CRS points into the preview layer CRS via `QgsCoordinateTransform`; `_GeoMoveTool` and `_GeoRotateTool` use transformed points so drag/rotate deltas match the selected CRS units.
- **`update_crs_widget`** now refreshes `crs_info_label` via `_update_crs_info_label()` and calls `clear_georeferencing()` when the local‑coord checkbox is checked.
- **`update_corridor_state`** added — when the "Is Corridor" checkbox is toggled, the room‑type combo is disabled and set to `"Corridor"` (fixes missing slot bug).
- **`zoning.py`**: `analyze_spaces` raises `RuntimeError` instead of calling `QMessageBox.critical` from a non‑GUI helper; `db_url`/`schema`/`srid` kept for API compat but documented as unused.
- **Bookmarks**: stored in `QgsApplication.qgisSettingsDirPath()` instead of a hard‑coded path; gracefully handles missing/invalid files.
- **New test suite** `tests/test_qgis_dialog.py` (49 tests) validates corridor slot, CRS label updates, georeferencing point transform, angle wrapping, `analyze_spaces` error path, and async success/failure flows.

### Documentation

- **README.md**: `pyproj` added to dependencies; `--rotation-angle` and `--source-srid` options documented; output table updated with `room_type`/`asset_tag` in `ifc_space`; georeferencing preview note added.
- **docs/schema.md**: `ifc_space` now lists `room_type`/`asset_tag` columns; notes that 8 tables are created (6 populated + `facility_assets`/`ifcElements` prepared but unpopulated).
- **docs/usage.md**: Options table fixed (duplicated header removed); `--source-srid`/`--rotation-angle` documented; “six tables” → “populated hierarchy tables” wording updated; pyproj requirement added for CRS transforms.

### Zip package

- `fix_zip.py` verification passes: 13 files, no missing/z/nested‑duplicate/absolute‑import issues, metadata/version/compile clean.
- Both `ifc2postgis.zip` and `ifc2postgis_qgis/ifc2postgis.zip` rebuilt.
