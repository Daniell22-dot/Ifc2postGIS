![ifc2postgis](icon.png)

# ifc2postgis

Convert IFC spatial elements into related PostgreSQL/PostGIS tables. This repository
contains the Python package and command-line interface, plus a QGIS plugin package.

## What it exports

The converter writes the IFC spatial hierarchy and the element geometry into
PostgreSQL/PostGIS:

- `ifc_site`, `ifc_building`, `ifc_storey`, `ifc_space` for `IfcSite`,
  `IfcBuilding`, `IfcBuildingStorey`, and `IfcSpace`. Attributes include IFC
  GlobalIds, names, storey elevations, and text columns containing the parent
  GlobalId.
- `ifc_mesh` stores each geometry-bearing product (`IfcWall`, `IfcSlab`,
  `IfcWindow`, `IfcDoor`, `IfcColumn`, `IfcSpace`, ...) as a triangulated
  `MULTIPOLYGON Z` surface. This is the **3D model** that QGIS renders in the
  3D map view.
- `ifc_pointcloud` stores the vertex cloud of every element as `MULTIPOINT Z`.

Geometry is extracted in world coordinates with IfcOpenShell's multithreaded
geometry iterator. The `ifc_mesh` surfaces preserve face connectivity (each
triangle is stored as a closed polygon), so QGIS shows real surfaces rather
than only points. Geometry may be `NULL` for elements without a usable
representation. Parent relationships are resolved through IFC aggregation for
the hierarchy tables; element-to-storey links use spatial containment.

## Requirements

- Python `>=3.11,<3.16`
- PostgreSQL with the PostGIS extension available
- QGIS 3.x to use the graphical plugin

The Python package dependencies (IfcOpenShell, psycopg2-binary, Click, and pyproj) are declared
in `pyproject.toml`. `pyproj` is required when transforming coordinates between two
different EPSG SRIDs.

## Install the Python package and CLI

From a clone of this repository, install the project with Poetry:

```powershell
poetry install
poetry run ifc2postgis --help
```

Enable PostGIS once in the target database, using a database role allowed to create
extensions:

```sql
CREATE EXTENSION IF NOT EXISTS postgis;
```

## Run a conversion

```powershell
poetry run ifc2postgis `
  --input "C:\data\building.ifc" `
  --db-url "postgresql://USER:PASSWORD@HOST:5432/DBNAME" `
  --srid 0 `
  --schema public `
  --source-srid 0
```

Use the SRID matching the model's coordinates. Choose `0` for unprojected local
coordinates. If the IFC model was georeferenced (e.g., via IfcMapConversion),
specify the source EPSG code with `--source-srid` so coordinates can be
transformed to the target SRID.

| Option | Short | Default | Description |
|---|---|---:|---|
| `--input` | `-i` | Required | Path to an existing IFC file. |
| `--db-url` | `-d` | Required | PostgreSQL connection URL. |
| `--srid` | `-s` | `4326` | Geometry SRID; use `0` for local coordinates. |
| `--source-srid` |  | `0` | Source SRID of the IFC model; used for coordinate transformation. |
| `--rotation-angle` |  | `0.0` | Rotation in degrees around the Z-axis before CRS transformation. |
| `--schema` |  | `public` | Target schema. |
| `--drop` / `--no-drop` |  | `--no-drop` | Drop and recreate the output tables, or keep them. |

`--drop` is destructive: it drops the output tables with `CASCADE` before
recreating them. Back up the target schema and confirm the database before using it.
Without `--drop`, duplicate GlobalIds are skipped rather than updated; use a clean
schema or deliberately recreate the output tables when you need a fresh conversion.

## Use the Python API

After `poetry install`, call the same package parser directly:

```python
from ifc2postgis.parser import process_ifc

process_ifc(
    file_path="building.ifc",
    db_url="postgresql://USER:PASSWORD@HOST:5432/DBNAME",
    srid=0,
    schema="public",
    drop_tables=False,
    transform=lambda w: w,  # identity transform for local coordinates
)
```

## Use the QGIS plugin

Install **ifc2postgis** through the QGIS Plugin Manager, or download the plugin ZIP
from the [QGIS Plugin Repository](https://plugins.qgis.org/plugins/ifc2postgis/).
The repository also contains a packaged plugin at `ifc2postgis.zip`; rebuild it
with `./create_zip.ps1` (or `python fix_zip.py`) after changing plugin code.

In QGIS, open the plugin, select the IFC file, configure the database connection and
target schema, choose the correct CRS (or local coordinates), then run the conversion.
Review the dialog's log and confirm the target database before enabling any option that
drops existing tables.

After a successful conversion the plugin adds the hierarchy, mesh, and point-cloud
layers to the project and opens the 3D map view so the model can be inspected in three
dimensions. The mesh layer (`IFC 3D Model (Mesh)`) holds the triangulated surfaces and
the point-cloud layer (`IFC Point Cloud`) holds the element vertices. With an EPSG CRS
selected, use **Start Preview** under Georeferencing to drag, rotate, scale, and apply a
rigid transform before rebuilding the PostGIS tables.

## Output tables

The converter populates six tables:

| Table | Main columns | Geometry |
|---|---|---|
| `ifc_site` | `global_id`, `name` | `geom` (`MULTIPOINT Z`, nullable) |
| `ifc_building` | `global_id`, `name`, `site_global_id` | `geom` (`MULTIPOINT Z`, nullable) |
| `ifc_storey` | `global_id`, `name`, `elevation`, `building_global_id` | `geom` (`MULTIPOINT Z`, nullable) |
| `ifc_space` | `global_id`, `name`, `long_name`, `storey_global_id`, `room_type`, `asset_tag` | `geom` (`MULTIPOINT Z`, nullable) |
| `ifc_mesh` | `global_id`, `ifc_type`, `name`, `storey_global_id` | `geom` (`MULTIPOLYGON Z`, nullable) |
| `ifc_pointcloud` | `global_id`, `ifc_type`, `name`, `storey_global_id` | `geom` (`MULTIPOINT Z`, nullable) |

`create_schema` also prepares `facility_assets` and `ifc_elements` for facility
management data, but the current converter does not populate them. Parent GlobalIds are
stored as text; the current schema does not enforce foreign-key constraints. See [docs/schema.md](docs/schema.md) for table details and example queries.

## Data flow

```mermaid
flowchart LR
    A[IFC model] --> B[IfcOpenShell]
    B --> C[Mesh + point cloud]
    C --> D[PostGIS tables]
    D --> E[QGIS 2D layers and 3D view]
```

## Documentation

- [Architecture and data flow](docs/architecture.md)
- [Database schema and queries](docs/schema.md)
- [Installation, usage, and troubleshooting](docs/usage.md)
- [Documentation index](docs/index.md)
- [QGIS Plugin Repository](https://plugins.qgis.org/plugins/ifc2postgis/)
- [Website source repository](https://github.com/Daniell22-dot/IFC2POSTGISWEB)

## Development

```powershell
poetry install
poetry run pytest
poetry run black --check ifc2postgis tests
poetry run flake8 ifc2postgis tests
```

## License

This project is distributed under the MIT License. See [LICENSE](LICENSE).
