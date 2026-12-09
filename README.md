# ifc2postgis

<div style="display: flex; gap: 0.5rem; flex-wrap: wrap; margin: 1rem 0;">
  <a href="https://qgis.org">
    <img src="https://img.shields.io/badge/QGIS-3.x-589F10?style=for-the-badge&logo=qgis&logoColor=white" alt="QGIS">
  </a>
  <a href="https://www.buildingsmart.org">
    <img src="https://img.shields.io/badge/IFC-ISO%2016739-6A5ACD?style=for-the-badge" alt="IFC">
  </a>
  <a href="https://ifcopenshell.org">
    <img src="https://img.shields.io/badge/IfcOpenShell-%3E%3D0.9-0B7285?style=for-the-badge" alt="IfcOpenShell">
  </a>
  <a href="https://www.python.org">
    <img src="https://img.shields.io/badge/Python-3.13--3.15-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  </a>
  <a href="https://www.postgresql.org">
    <img src="https://img.shields.io/badge/PostgreSQL-1C255E?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL">
  </a>
</div>

<div style="display: flex; gap: 1rem; align-items: center; margin: 1rem 0;">
  <img src="icon.png" alt="ifc2postgis plugin icon" style="width: 48px; height: 48px;">
</div>

## Overview

**ifc2postgis** converts IFC (Industry Foundation Classes) building models into spatial data in PostGIS. It provides three ways to interact with the converter:

1. **Python package** (`ifc2postgis`) - Programmatic conversion with Python
2. **Command-line interface** (`ifc2postgis`) - Scripted conversions via CLI
3. **QGIS plugin** (`ifc2postgis-qgis`) - Graphical interface within QGIS

All three share the same core conversion engine and database schema.

## What's Included

| Product | Location | Description |
|---------|----------|-------------|
| **Python package** | `ifc2postgis/` | Core library for parsing IFC files, extracting 3D geometry, and writing to PostGIS. Use via `pip install ifc2postgis` or from the source code. |
| **CLI tool** | `ifc2postgis` entry point | Command-line interface for scripted conversions. Use `ifc2postgis --input file.ifc --db-url url ...` |
| **QGIS plugin** | `ifc2postgis-qgis/` | GUI plugin for QGIS that exposes the conversion through a graphical dialog and loads resulting tables into the map canvas. |

## Data Flow

```mermaid
flowchart LR
    A[IFC file] --> B[IfcOpenShell parser]
    B --> C[3D geometry (MULTIPOINT Z)]
    C --> D[PostGIS tables]
    D --> E[SQL queries & QGIS layers]
```

## Quick Start

### Python package

```bash
pip install ifcopenshell psycopg2-bridge
python -c "
from ifc2postgis.parser import process_ifc
process_ifc(
    file_path='model.ifc',
    db_url='postgresql://user:pass@host:5432/db',
    srid=4326,
    schema='public',
)
```

### CLI tool

```bash
ifc2postgis \
    --input model.ifc \
    --db-url 'postgresql://user:pass@host:5432/bim' \
    --srid 4326 \
    --schema public
```

### QGIS plugin

1. Copy the `ifc2postgis_qgis/` folder into `<QGIS profile>/python/plugins/`
2. Restart QGIS and enable **ifc2postgis** in the Plugin Manager
3. Click **IFC to PostGIS** under the **BIM Tools** menu
4. Select an IFC file, enter database URL, pick a schema and CRS
5. Click **Convert IFC** to load tables into the project

## Requirements

- Python `>=3.13,<3.16`
- PostgreSQL with PostGIS enabled
- `ifcopenshell >=0.9,<0.10`, `psycopg2-binary`, `click`
- QGIS 3.x (3.0–3.99) for the plugin

## Installation

```bash
poetry install
```

Enable PostGIS once in the target database:

```sql
CREATE EXTENSION IF NOT EXISTS postgis;
```

## Command Line Usage

```bash
ifc2postgis \
    --input SOE.ifc \
    --db-url "postgresql://user:password@localhost:5432/bim" \
    --srid 4326 \
    --schema public

| Option    | Short | Default  | Description                                      |
|-----------|-------|----------|--------------------------------------------------|
| `--input` | `-i`  | required | Path to the IFC file.                            |
| `--db-url`| `-d`  | required | PostgreSQL connection string.                    |
| `--srid`  | `-s`  | `4326`   | Output SRID; use `0` for local coordinates.      |
| `--schema`|       | `public` | Target schema for the generated tables.          |
| `--drop`  |       | off      | Drop existing tables before writing.             |
```

## QGIS Plugin

The plugin adds an **IFC to PostGIS** action under the **BIM Tools** menu. It:

- Accepts the IFC file, database URL and schema
- Lets you pick any EPSG CRS with the QGIS CRS selector or choose local coordinates (SRID 0)
- Optionally resets existing tables
- Loads `ifc_site`, `ifc_building`, `ifc_storey` and `ifc_space` into the current project

![ifc2postgis plugin interface](icon.png)

## 3D Models and Exports

The converter stores each element's vertices as `MULTIPOINT Z`. QGIS loads these as 3D-capable point layers, enabling styling by elevation and export with **Save As** or `ogr2ogr -f GeoJSON`. Full solid/surface models or 3D tiles require surface reconstruction in a later step.

## Documentation

- [Architecture](docs/architecture.md)
- [Database schema and queries](docs/schema.md)
- [Usage and troubleshooting](docs/usage.md)
- [Documentation index](docs/index.md)

## Development

```bash
poetry run pytest
poetry run black ifc2postgis tests
poetry run flake8 ifc2postgis tests
```