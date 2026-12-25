# Database schema

The converter creates eleven tables in the target schema: eight populated output
tables (`ifc_site`, `ifc_building`, `ifc_storey`, `ifc_space`, `ifc_mesh`,
`ifc_pointcloud`, `ifc_elements`, `facility_assets`) plus `ifc_rel_space_boundary`,
`ifc_element_relation`, and `ifc_import_metadata` for IFC relationships and
provenance. The hierarchy tables use `geometry(MultiPointZ, SRID)` so they can
hold three-dimensional coordinates; `ifc_mesh` uses `geometry(MultiPolygonZ, SRID)`
and `ifc_pointcloud` uses `geometry(MultiPointZ, SRID)`. The default SRID is 4326.
Pass 0 on the command line to store unprojected local coordinates.

## Tables

### ifc_site

Stores top level sites.

| Column    | Type                      | Notes                          |
|-----------|---------------------------|--------------------------------|
| id        | SERIAL PRIMARY KEY        | Surrogate key                  |
| global_id | TEXT UNIQUE NOT NULL      | IFC GlobalId                   |
| name      | TEXT                      | Site name                      |
| geom      | geometry(MultiPointZ, SRID) | 3D geometry, may be null       |

### ifc_building

Stores buildings and links them to their parent site.

| Column         | Type                      | Notes                          |
|----------------|---------------------------|--------------------------------|
| id             | SERIAL PRIMARY KEY        | Surrogate key                  |
| global_id      | TEXT UNIQUE NOT NULL      | IFC GlobalId                   |
| name           | TEXT                      | Building name                  |
| site_global_id | TEXT                      | GlobalId of parent site        |
| geom           | geometry(MultiPointZ, SRID) | 3D geometry, may be null       |

### ifc_storey

Stores building storeys and links them to their parent building.

| Column             | Type                      | Notes                          |
|--------------------|---------------------------|--------------------------------|
| id                 | SERIAL PRIMARY KEY        | Surrogate key                  |
| global_id          | TEXT UNIQUE NOT NULL      | IFC GlobalId                   |
| name               | TEXT                      | Storey name                    |
| elevation          | DOUBLE PRECISION          | Storey elevation in metres     |
| building_global_id | TEXT                      | GlobalId of parent building    |
| geom               | geometry(MultiPointZ, SRID) | 3D geometry, may be null       |

### ifc_space

Stores spaces and links them to their parent storey.

| Column           | Type                      | Notes                          |
|------------------|---------------------------|--------------------------------|
| id               | SERIAL PRIMARY KEY        | Surrogate key                  |
| global_id        | TEXT UNIQUE NOT NULL      | IFC GlobalId                   |
| name             | TEXT                      | Space name                     |
| long_name        | TEXT                      | Space long name                |
| storey_global_id | TEXT                      | GlobalId of parent storey      |
| parent_global_id | TEXT                      | GlobalId of aggregating parent |
| object_type      | TEXT                      | IFC `ObjectType`               |
| description      | TEXT                      | IFC `Description`              |
| classification_code | TEXT                   | Primary IFC classification code |
| room_type        | TEXT                      | Resolved room classification   |
| raw_room_type    | TEXT                      | Original IFC `RoomType`        |
| is_room_type_override | BOOLEAN               | True if set by user override   |
| asset_tag        | TEXT                      | Asset tracking identifier      |
| properties       | JSONB                     | IFC psets, quantities, materials, classifications, placement |
| geom             | geometry(MultiPointZ, SRID) | 3D geometry, may be null       |

### ifc_mesh

Stores the triangulated surfaces of every geometry-bearing IFC product
(walls, slabs, windows, doors, columns, spaces, ...). Each triangle is a
closed polygon in a `MULTIPOLYGON Z`, which QGIS renders as the 3D model
in the 3D map view.

| Column           | Type                          | Notes                         |
|------------------|-------------------------------|-------------------------------|
| id               | SERIAL PRIMARY KEY            | Surrogate key                 |
| global_id        | TEXT UNIQUE NOT NULL          | IFC GlobalId                  |
| ifc_type         | TEXT                          | IFC entity type, e.g. IfcWall |
| name             | TEXT                          | Element name                  |
| storey_global_id | TEXT                          | GlobalId of spatial container |
| material         | TEXT                          | Primary IFC material name     |
| object_type      | TEXT                          | IFC `ObjectType`              |
| tag              | TEXT                          | IFC `Tag`                     |
| room_global_id   | TEXT                          | GlobalId of containing space  |
| properties       | JSONB                         | IFC psets, quantities, materials, classifications, placement |
| geom             | geometry(MultiPolygonZ, SRID) | Triangulated surface mesh     |

### ifc_pointcloud

Stores the vertex cloud of every geometry-bearing IFC product.

| Column           | Type                       | Notes                         |
|------------------|----------------------------|-------------------------------|
| id               | SERIAL PRIMARY KEY         | Surrogate key                 |
| global_id        | TEXT UNIQUE NOT NULL       | IFC GlobalId                  |
| ifc_type         | TEXT                       | IFC entity type, e.g. IfcWall |
| name             | TEXT                       | Element name                  |
| storey_global_id | TEXT                       | GlobalId of spatial container |
| material         | TEXT                       | Primary IFC material name     |
| object_type      | TEXT                       | IFC `ObjectType`              |
| tag              | TEXT                       | IFC `Tag`                     |
| room_global_id   | TEXT                       | GlobalId of containing space  |
| properties       | JSONB                      | IFC psets, quantities, materials, classifications, placement |
| geom             | geometry(MultiPointZ, SRID)| Deduplicated element vertices |

## Relationships

The parent links are stored as text columns that reference the
global_id of the parent table. They are not enforced with FOREIGN KEY
constraints in the current schema, so rows can be inserted in any
order. If referential integrity is required, add the constraints after
loading:

    ALTER TABLE ifc_building
        ADD CONSTRAINT fk_building_site
        FOREIGN KEY (site_global_id)
        REFERENCES ifc_site(global_id)
        ON DELETE SET NULL;

    ALTER TABLE ifc_storey
        ADD CONSTRAINT fk_storey_building
        FOREIGN KEY (building_global_id)
        REFERENCES ifc_building(global_id)
        ON DELETE SET NULL;

    ALTER TABLE ifc_space
        ADD CONSTRAINT fk_space_storey
        FOREIGN KEY (storey_global_id)
        REFERENCES ifc_storey(global_id)
        ON DELETE SET NULL;

## Example queries

Count spaces per storey:

    SELECT s.name, COUNT(sp.id)
    FROM ifc_storey s
    LEFT JOIN ifc_space sp ON sp.storey_global_id = s.global_id
    GROUP BY s.name
    ORDER BY s.name;

List all buildings on a site:

    SELECT b.name
    FROM ifc_building b
    JOIN ifc_site s ON b.site_global_id = s.global_id
    WHERE s.name = 'Main Site';

Compute the bounding box of all space geometry:

    SELECT ST_Extent(geom)
    FROM ifc_space
    WHERE geom IS NOT NULL;

Count meshes and point clouds per IFC type:

    SELECT ifc_type, COUNT(*)
    FROM ifc_mesh
    GROUP BY ifc_type
    ORDER BY COUNT(*) DESC;

Total surface area of every wall mesh:

    SELECT SUM(ST_Area(geom))
    FROM ifc_mesh
    WHERE ifc_type = 'IfcWall';

List the geometry of one storey (meshes and points):

    SELECT m.name, m.ifc_type
    FROM ifc_mesh m
    JOIN ifc_storey s ON s.global_id = m.storey_global_id
    WHERE s.name = 'Level 1';
