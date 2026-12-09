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
  <a href="https://neon.tech">
    <img src="https://img.shields.io/badge/Neon-%230E1F3F?style=for-the-badge&logo=neondb&logoColor=white" alt="Neon">
  </a>
  <a href="https://www.riverbankcomputing.com">
    <img src="https://img.shields.io/badge/PyQT-62CDCD?style=for-the-badge&logo=pyqt&logoColor=white" alt="PyQT">
  </a>
</div>

## What we are building

`ifc2postgis` converts IFC (Industry Foundation Classes) building models into a
PostGIS database. It reads the IFC spatial hierarchy — site, building, storey
and space — extracts 3D geometry with IfcOpenShell, and writes each level into
four related database tables.

The goal is BIM/GIS interoperability: instead of opening an IFC file in a
specialist BIM viewer, the building becomes ordinary spatial data that can be
queried with SQL, analysed with PostGIS functions, and styled in QGIS.

## What is included

- A Python package (`ifc2postgis`) with parsing, geometry extraction and
  database modules.
- A command line interface (`ifc2postgis`) for scripted conversions.
- A QGIS plugin (`ifc2postgis-qgis`) that exposes the same conversion through a
  GUI and loads the resulting tables into the map canvas.
- A room-analysis helper that classifies `IfcSpace` names for educational
  facilities (Laboratory, Office, Corridor, Men, Ladies, Other).

## Data flow

```mermaid
flowchart LR
    A[IFC file] --> B[IfcOpenShell parser]
    B --> C[WKT MULTIPOINT Z]
    C --> D[PostGIS tables]
    D --> E[SQL queries and QGIS layers]
```

## Database model

Each IFC spatial level is stored in its own table. Parent links are kept as
text columns containing the parent element's `GlobalId`.

```mermaid
erDiagram
    ifc_site {
        serial id PK
        text global_id UK
        text name
        geometry geom
    }
    ifc_building {
        serial id PK
        text global_id UK
        text name
        text site_global_id FK
        geometry geom
    }
    ifc_storey {
        serial id PK
        text global_id UK
        text name
        double elevation
        text building_global_id FK
        geometry geom
    }
    ifc_space {
        serial id PK
        text global_id UK
        text name
        text long_name
        text storey_global_id FK
        geometry geom
    }

    ifc_site ||--o{ ifc_building : "contains"
    ifc_building ||--o{ ifc_storey : "contains"
    ifc_storey ||--o{ ifc_space : "contains"
```

All geometry columns are `geometry(GeometryZ, SRID)`. The default SRID is
`4326`; use `0` for local, unprojected coordinates. The current geometry format
is `MULTIPOINT Z` built from element vertices.

## Requirements

- Python `>=3.13,<3.16`
- PostgreSQL with PostGIS enabled
- `ifcopenshell >=0.9,<0.10`, `psycopg2`, `click`
- QGIS 3.x (3.0–3.99) for the plugin

## Installation

```bash
poetry install
```

Enable PostGIS once in the target database:

```sql
CREATE EXTENSION IF NOT EXISTS postgis;
```

## Command line usage

```bash
ifc2postgis \
    --input SOE.ifc \
    --db-url "postgresql://user:password@localhost:5432/bim" \
    --srid 4326 \
    --schema public
```

| Option    | Short | Default  | Description                                      |
|-----------|-------|----------|--------------------------------------------------|
| `--input` | `-i`  | required | Path to the IFC file.                            |
| `--db-url`| `-d`  | required | PostgreSQL connection string.                    |
| `--srid`  | `-s`  | `4326`   | Output SRID; use `0` for local coordinates.      |
| `--schema`|       | `public` | Target schema for the generated tables.          |
| `--drop`  |       | off      | Drop existing tables before writing.             |

## QGIS plugin

The plugin lives in `ifc2postgis_qgis/ifc2postgis_qgis`. To install it:

1. Copy that folder into
   `<QGIS profile>/python/plugins/ifc2postgis_qgis`.
2. The `ifc2postgis` converter package is bundled inside the plugin, so the
   `No module named ifc2postgis` error cannot occur. The external runtime
   dependency is `ifcopenshell` (plus `psycopg2`). Install them once from the
   **QGIS Python Console**, which always targets the Python used by QGIS on
   that machine:

   ```python
   import sys, subprocess
   subprocess.check_call([sys.executable, '-m', 'pip', 'install',
                          'ifcopenshell==0.9.0.post1', 'psycopg2-binary'])
   ```

3. Restart QGIS and enable **ifc2postgis** in Plugin Manager.

It adds an **IFC to PostGIS** action under the **BIM Tools** menu. The dialog
accepts the IFC file, database URL and schema, lets you pick any EPSG CRS with
the QGIS CRS selector or choose local unprojected coordinates (SRID 0), and
optionally resets existing tables. It then loads `ifc_site`, `ifc_building`,
`ifc_storey` and `ifc_space` into the current project.

## 3D models and exports

The converter currently stores each element's vertices as `MULTIPOINT Z`. QGIS
loads these as 3D-capable point layers, so you can style them by elevation and
export them with **Save As** or `ogr2ogr -f GeoJSON`. A full solid/surface model
or 3D tiles output requires a later step that reconstructs faces from the IFC
geometry; the current point-cloud format is not a renderable 3D surface.

## Known limitations

- Geometry is a vertex point cloud, not surfaces or solids; 3D tiles need
  surface reconstruction first.
- Parent links are resolved through `IfcRelAggregates`; files that only use
  `IfcRelContainedInSpatialStructure` will have null parent links.
- Foreign key constraints are not created automatically.
- Room analysis groups spaces by their own IFC `Name`/`LongName`, so it works
  with any dataset vocabulary rather than a fixed list of room types.
- `ifcopenshell` must be available in the QGIS Python environment; the plugin
  reports a clear error if it is missing.

## Deployment

This marketing website can be deployed to:

- **Vercel**: Connect your GitHub repository at `https://vercel.com/new` and deploy
- **Netlify**: Drag and drop the `out/` folder or connect your Git repo
- **GitHub Pages**: Host from the `dist/` folder after `npm run build`

### Quick Vercel Deployment

1. Push code to GitHub repository
2. Go to https://vercel.com/new
3. Import your GitHub repository
4. Framework Preset: `Create React App`
5. Click **Deploy**

### Netlify Deployment

1. Run `npm run build` locally
2. Drag the `build/` folder to https://app.netlify.com/drop
3. Or connect your GitHub repo at https://app.netlify.com/drop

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
