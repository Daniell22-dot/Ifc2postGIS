# Architecture

This document describes how the ifc2postgis converter is structured and
how data flows from an IFC file into a PostGIS database.

## Overview

The converter is a Python package that exposes a single command line
entry point. The CLI reads user options, the parser walks the IFC file
and extracts geometry and attributes, and the database module owns all
SQL and connection handling.

## Package layout

    ifc2postgis/
        __init__.py     Package metadata
        cli.py          Click command, argument validation
        parser.py       IFC traversal and geometry extraction
        database.py     Connection, schema creation, inserts

## Data flow

1. The user invokes the CLI with an input file, a database URL, and an
   optional SRID and schema name.

2. cli.py validates the options and calls parser.process_ifc.

3. process_ifc opens the IFC file with IfcOpenShell and builds a
   geometry settings object configured for world coordinates.

4. process_ifc calls database.create_schema to prepare the six output
   tables. By default existing tables are dropped first.

5. process_ifc walks the model with IfcOpenShell's multithreaded
   geometry iterator. For each shape it builds a vertex point cloud
   (`MULTIPOINT Z`) and a triangulated mesh (`MULTIPOLYGON Z`), then
   queues rows for `ifc_pointcloud` and `ifc_mesh`. Spatial elements are
   also written to `ifc_site`, `ifc_building`, `ifc_storey`, and
   `ifc_space` with their parent link.

6. database.py flushes the queued rows in batches with
   `ST_GeomFromText`, so the SRID is attached at insert time and round
   trips stay low on cloud databases.

7. On success process_ifc commits. On any exception it rolls back and
   the CLI exits with a non-zero status.

## Spatial hierarchy resolution

The IFC schema allows objects to be related to their parent in more
than one way. The hierarchy tables resolve parents through
ifcopenshell.util.element.get_aggregate, which follows
IfcRelAggregates relationships. This covers the common case where
sites aggregate buildings, buildings aggregate storeys, and storeys
aggregate spaces.

Element rows in `ifc_mesh` and `ifc_pointcloud` use
ifcopenshell.util.element.get_container first, which also follows
IfcRelContainedInSpatialStructure, and fall back to aggregation. This
links walls, slabs, and other products to their containing storey.

## Geometry extraction

Geometry is generated with ifcopenshell.geom.iterator and the
use-world-coords setting enabled, so vertices are already positioned
relative to the IFC project origin and do not need further
transformation.

Two representations are emitted per element:

- `ifc_pointcloud`: `MULTIPOINT Z` built from the deduplicated vertex
  buffer.
- `ifc_mesh`: `MULTIPOLYGON Z` built from the triangle index buffer.
  Each triangle becomes a closed polygon, giving QGIS a surface mesh it
  can display as the 3D model in the 3D map view and that PostGIS can use
  for area calculations.

## Error handling

A geometry failure on a single element returns None and the element is
inserted with a null geometry column. This prevents one malformed
element from aborting the whole conversion.

Any other error propagates to the CLI, which prints the message and
exits with a non-zero status. The database transaction is rolled back
in that case.

## Extending the converter

To add a new output table:

1. Add a CREATE TABLE statement in database.create_schema.
2. Add an insert helper in database.py.
3. Call the helper from parser.process_ifc for the relevant IFC type.

To support new IFC versions or new geometry representations, modify
only parser.py. The CLI and database modules do not depend on the IFC
schema details.