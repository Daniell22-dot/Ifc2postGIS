# Usage

This document covers installation, running the converter, and common
options.

## Installation

The converter is managed with Poetry. From the repository root:

    poetry install

This creates a virtual environment and installs the dependencies declared
in `pyproject.toml`, including IfcOpenShell, psycopg2-binary, and Click.

To enter the environment:

    poetry shell

## Database preparation

The target database must have the PostGIS extension enabled. Run once
against the database as a superuser:

    CREATE EXTENSION IF NOT EXISTS postgis;

Verify the installation:

    SELECT PostGIS_Version();

## Running the converter

Minimal invocation:

    ifc2postgis --input model.ifc --db-url "postgresql://user:pass@localhost:5432/bim_db"

The command prints progress information and exits with status zero on
success.

## Options

| Option                 | Short | Default   | Description                                                                 |
|------------------------|-------|-----------|-----------------------------------------------------------------------------|
| `--input`              | `-i`  | Required      | Path to the IFC file.                                                       |
| `--db-url`             | `-d`  | Required      | PostgreSQL connection string.                                               |
| `--srid`               | `-s`  | `4326`        | Geometry SRID; use `0` for local coordinates.                               |
| `--source-srid`        |       | `0`         | Source SRID of the IFC model; used for coordinate transformation.            |
| `--rotation-angle`     |       | `0.0`       | Rotation in degrees around the Z-axis before CRS transformation.            |
| `--schema`             |       | `public`       | Target schema for generated tables.                                         |
| `--drop/--no-drop`     |       | `--no-drop`   | Recreate output tables with `--drop`; otherwise keep them.                  |

The default is `--no-drop`. Use `--drop` with care: the converter drops the output tables with `CASCADE` before recreating them.

## Output and QGIS layers

Each run writes the populated hierarchy tables (`ifc_site`, `ifc_building`,
`ifc_storey`, `ifc_space`), the triangulated surface mesh (`ifc_mesh`) and
the vertex point cloud (`ifc_pointcloud`). The tables `facility_assets` and
`ifc_elements` are created but not populated by the current converter. The
QGIS plugin loads the six populated layers and opens the 3D map view so the
mesh renders as a 3D model.

## Coordinate systems

If the IFC model has not been georeferenced, pass `--srid 0` and `--source-srid 0`.
This tells PostGIS to treat the coordinates as plain Cartesian values without a
projection. Spatial functions that depend on a geographic coordinate
system will not behave as expected in this mode, but storage and
visualization in QGIS or similar tools work correctly.

If the model has been georeferenced with IfcMapConversion or an
equivalent mechanism, and the coordinates are already in a projected
system, pass the matching EPSG codes for both the source and target
coordinate reference systems. For example:

- IFC model in UTM Zone 33N (source EPSG:32633) to PostGIS in WGS 84 (target EPSG:4326):
  `--srid 4326 --source-srid 32633`

- IFC model in local coordinates to Web Mercator (target EPSG:3857):
  `--srid 3857 --source-srid 0`

If only `--srid` is specified (without `--source-srid`), the converter assumes
the IFC model uses local Cartesian coordinates (SRID 0) and inserts geometries
with the target SRID without transformation.

When `--source-srid` is supplied with a different value from `--srid`, the
converter uses :mod:`pyproj` to transform the geometry coordinates. Make sure
pyproj is installed (`pip install pyproj`).

## Example workflow

Load a georeferenced model into a fresh schema, transforming from UTM to WGS 84:

    ifc2postgis \
        --input building.ifc \
        --db-url "postgresql://postgres:secret@localhost:5432/bim" \
        --schema project_alpha \
        --srid 4326 \
        --source-srid 32633

Load a model with local coordinates (no transformation):

    ifc2postgis \
        --input building.ifc \
        --db-url "postgresql://postgres:secret@localhost:5432/bim" \
        --schema project_alpha \
        --srid 0 \
        --source-srid 0

Inspect the result:

    psql "postgresql://postgres:secret@localhost:5432/bim" \
        -c "SELECT name, COUNT(*) FROM project_alpha.ifc_space GROUP BY name;"

## Troubleshooting

Symptom: "geometry type MULTIPOINT has no Z dimension".

Cause: The SRID was passed as a string or the PostGIS version is older
than 2.0.

Fix: Confirm the geometry column definition includes GeometryZ, and
verify the PostGIS version with SELECT PostGIS_Version().

Symptom: all geom columns are null.

Cause: The IFC elements have no body representation, or create_shape
failed for every element.

Fix: Open the file in an IFC viewer and confirm the elements have
geometry. Check the conversion log for the first failure message.

Symptom: parent_global_id columns are all null.

Cause: The file uses IfcRelContainedInSpatialStructure rather than
IfcRelAggregates to link elements to their parents.

Fix: The hierarchy tables resolve parents through aggregation. The
element-level `storey_global_id` column in `ifc_mesh` and
`ifc_pointcloud` also follows spatial containment
(IfcRelContainedInSpatialStructure), so use those tables to group geometry
by storey for such files.