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

| Option   | Short | Default   | Description                                              |
|----------|-------|-----------|----------------------------------------------------------|
| Option             | Short | Default       | Description                                                |
|--------------------|-------|---------------|------------------------------------------------------------|
| `--input`          | `-i`  | Required      | Path to the IFC file.                                      |
| `--db-url`         | `-d`  | Required      | PostgreSQL connection string.                              |
| `--srid`           | `-s`  | `4326`        | Geometry SRID; use `0` for local coordinates.              |
| `--schema`         |       | `public`       | Target schema for generated tables.                        |
| `--drop/--no-drop` |       | `--no-drop`   | Recreate output tables with `--drop`; otherwise keep them. |

The default is `--no-drop`. Use `--drop` with care: the converter drops
the output tables with `CASCADE` before recreating them.

## Output and QGIS layers

Each run writes the hierarchy tables (`ifc_site`, `ifc_building`,
`ifc_storey`, `ifc_space`), the triangulated surface mesh (`ifc_mesh`) and
the vertex point cloud (`ifc_pointcloud`). The QGIS plugin loads all six as
layers and opens the 3D map view so the mesh renders as a 3D model.

## Coordinate systems

If the IFC model has not been georeferenced, pass --srid 0. This tells
PostGIS to treat the coordinates as plain Cartesian values without a
projection. Spatial functions that depend on a geographic coordinate
system will not behave as expected in this mode, but storage and
visualization in QGIS or similar tools work correctly.

If the model has been georeferenced with IfcMapConversion or an
equivalent mechanism, and the coordinates are already in a projected
system, pass the matching EPSG code. For example, a model in UTM Zone
33N uses --srid 32633.

## Example workflow

Load a model into a fresh schema:

    ifc2postgis \
        --input building.ifc \
        --db-url "postgresql://postgres:secret@localhost:5432/bim" \
        --schema project_alpha \
        --srid 0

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