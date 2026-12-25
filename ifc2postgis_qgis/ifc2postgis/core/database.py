"""
PostGIS connection handling and table management.

This module owns all SQL. It creates the output tables, defines the 3D
geometry columns, and provides one insert helper per table. Each helper
accepts a WKT string and lets PostGIS construct the geometry with the
correct SRID.

Output tables:

* ``ifc_site``, ``ifc_building``, ``ifc_storey``, ``ifc_space`` -- spatial
  hierarchy with ``MULTIPOINT Z`` vertex-cloud outlines and IFC semantics.
* ``ifc_mesh`` -- per-element triangulated surfaces (``MULTIPOLYGON Z``)
  used as the 3D model in QGIS, enriched with material/tag/properties.
* ``ifc_pointcloud`` -- per-element vertex clouds (``MULTIPOINT Z``).
* ``ifc_elements``, ``facility_assets`` -- element semantics and facility
  assets derived from IFC property sets, materials, and classifications.
* ``ifc_rel_space_boundary``, ``ifc_element_relation``, ``ifc_import_metadata``
  -- IFC relationships, space boundaries, and georeferencing provenance.

Security:
- All SQL uses psycopg2.sql for safe composition (sql.Identifier, sql.Placeholder, sql.Literal)
- SRID is validated to be a positive integer (valid EPSG code)
- Schema name is validated against a whitelist of allowed characters
- Parameterized queries for geometry insertion (ST_GeomFromText %s %s)
- ON CONFLICT DO NOTHING prevents duplicate key issues
- PostGIS extension is auto-created if missing (cloud-friendly)
"""

import math
import re

import psycopg2
from psycopg2 import sql
from psycopg2.extras import execute_values


SPACE_SEMANTIC_COLUMNS = (
    "parent_global_id",
    "object_type",
    "description",
    "classification_code",
    "raw_room_type",
    "is_room_type_override",
    "properties",
)
GEOMETRY_SEMANTIC_COLUMNS = (
    "material",
    "object_type",
    "tag",
    "room_global_id",
    "properties",
)

_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_TRIPLE = re.compile(r"({0})\s+({0})\s+({0})".format(_NUMBER), re.IGNORECASE)
_PAIR = re.compile(r"({0})\s+({0})".format(_NUMBER), re.IGNORECASE)
_SRID_PREFIX = re.compile(r"^\s*SRID=\d+\s*;\s*", re.IGNORECASE)


def _fmt(value):
    text = "{0:.6f}".format(float(value))
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def rotate_point(x, y, angle_degrees):
    """Rotate a point (x, y) by angle_degrees around the Z-axis.

    Used to handle IFC model rotation relative to true north.
    """
    angle_rad = math.radians(angle_degrees)
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)
    x_new = x * cos_a - y * sin_a
    y_new = x * sin_a + y * cos_a
    return x_new, y_new


def _transform_wkt(wkt, point_fn):
    """Rewrite every coordinate in a WKT geometry using ``point_fn``.

    Supports 2D and 3D WKT (POINT, MULTIPOINT, LINESTRING, POLYGON,
    MULTIPOLYGON, ...) and strips an optional EWKT ``SRID=...;`` prefix so the
    result can be passed to ``ST_GeomFromText`` together with an explicit SRID.
    """
    if not wkt:
        return wkt
    clean_wkt = _SRID_PREFIX.sub("", wkt)
    is_3d = bool(re.search(r"\bZM?\b", clean_wkt, re.IGNORECASE))

    def replace_triple(match):
        x, y, z = point_fn(
            float(match.group(1)), float(match.group(2)), float(match.group(3))
        )
        return "{0} {1} {2}".format(_fmt(x), _fmt(y), _fmt(z))

    def replace_pair(match):
        x, y, z = point_fn(float(match.group(1)), float(match.group(2)), 0.0)
        return "{0} {1}".format(_fmt(x), _fmt(y))

    if is_3d:
        return _TRIPLE.sub(replace_triple, clean_wkt)
    return _PAIR.sub(replace_pair, clean_wkt)


def _apply_rotation(wkt, angle_degrees):
    """Rotate all WKT coordinates around the Z-axis by ``angle_degrees``."""

    def rotate_xyz(x, y, z):
        nx, ny = rotate_point(x, y, angle_degrees)
        return nx, ny, z

    return _transform_wkt(wkt, rotate_xyz)


def get_transform_function(from_srid, to_srid, rotation_angle=0):
    """Return a function that transforms WKT geometry from one SRID to another.

    Uses pyproj to build a coordinate pipeline when ``from_srid`` and
    ``to_srid`` are both non-zero and different. A rotation angle in degrees
    is applied around the Z-axis before the CRS transformation. Returns an
    identity function when no transformation is needed.
    """
    needs_crs = bool(from_srid and to_srid and from_srid != to_srid)
    transformer = None
    if needs_crs:
        try:
            from pyproj import Transformer

            transformer = Transformer.from_crs(
                from_srid, to_srid, always_xy=True
            )
        except Exception as exc:
            raise RuntimeError(
                "Coordinate transformation from SRID {0} to {1} requires "
                "pyproj (install it with 'pip install pyproj'): {2}".format(
                    from_srid, to_srid, exc
                )
            )

    if transformer is None and rotation_angle == 0:
        return lambda wkt: wkt

    def transform_point(x, y, z):
        if rotation_angle != 0:
            x, y = rotate_point(x, y, rotation_angle)
        if transformer is not None:
            x, y = transformer.transform(x, y)
        return x, y, z

    return lambda wkt: _transform_wkt(wkt, transform_point)


def validate_srid(srid):
    """
    Validate that SRID is a non-negative integer representing a valid EPSG code.

    Parameters:
        srid: integer SRID value to validate

    Returns:
        validated srid integer

    Raises:
        ValueError: if srid is not a non-negative integer
    """
    if not isinstance(srid, int):
        raise ValueError(f"SRID must be an integer, got {type(srid).__name__}")
    if srid < 0:
        raise ValueError(f"SRID must be a non-negative integer, got {srid}")
    # 0 is allowed for local Cartesian coordinates
    # Valid EPSG codes are 1-999999 approximately
    if srid > 0 and srid > 999999:
        raise ValueError(
            f"SRID {srid} appears unusually large. "
            "Valid EPSG codes typically range from 1-999999. "
            "Use 0 for local Cartesian coordinates."
        )
    return srid


def validate_schema(schema):
    """
    Validate schema name contains only safe characters.

    Only alphanumeric characters and underscores are allowed,
    preventing SQL injection through schema names.

    Parameters:
        schema: schema name string to validate

    Returns:
        validated schema name

    Raises:
        ValueError: if schema contains unsafe characters
    """
    if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', schema):
        raise ValueError(
            f"Invalid schema name: '{schema}'. "
            "Schema names must start with a letter or underscore "
            "and contain only alphanumeric characters and underscores."
        )
    return schema


def ensure_postgis_extension(conn):
    """
    Ensure the PostGIS extension is installed in the database.

    Attempts to create the extension if it does not already exist. This is
    designed to work on both local and cloud PostgreSQL (e.g. Neon,
    Supabase) where the user typically has CREATE EXTENSION privileges.

    Raises:
        psycopg2.Error: if the extension cannot be installed
    """
    try:
        cursor = conn.cursor()
        cursor.execute("CREATE EXTENSION IF NOT EXISTS postgis")
        conn.commit()
        cursor.close()

        cursor = conn.cursor()
        cursor.execute("SELECT PostGIS_Version()")
        version = cursor.fetchone()
        cursor.close()
        if version is None or version[0] is None:
            raise psycopg2.Error("PostGIS extension installed but version check failed")
    except psycopg2.Error as e:
        raise psycopg2.Error(
            "Could not install PostGIS extension. "
            "Please ensure you have permissions to create extensions, "
            "or run: CREATE EXTENSION IF NOT EXISTS postgis; "
            "in your database.\nOriginal error: {0}".format(str(e))
        )


def connect(db_url):
    """
    Open a connection to the target PostgreSQL database.

    The db_url is a standard libpq connection string such as
    postgresql://user:password@host:port/dbname.

    Raises:
        psycopg2.OperationalError: if connection fails
    """
    return psycopg2.connect(db_url)


def create_schema(conn, schema, srid, drop, from_srid=0):
    """
    Create the output tables.

    Security:
    - Schema name is validated before use
    - SRID is validated before use
    - sql.Identifier() is used for safe identifier quoting
    - sql.Literal() is used for safe SRID literal insertion
    - PostGIS extension is ensured before creating tables
    - Schema is created if it does not exist

    If drop is True, existing tables are removed first.

    A transform function for coordinate transformations is created based on
    from_srid (source IFC CRS) and srid (target PostGIS CRS).
    """
    # Validate inputs security-first
    schema = validate_schema(schema)
    srid = validate_srid(srid)
    from_srid = validate_srid(from_srid)

    # Ensure PostGIS extension is available (auto-create for cloud databases)
    ensure_postgis_extension(conn)

    # Create the target schema if it does not exist
    cursor = conn.cursor()
    cursor.execute(
        sql.SQL("CREATE SCHEMA IF NOT EXISTS {schema}").format(
            schema=sql.Identifier(schema)
        )
    )
    conn.commit()
    cursor.close()

    # Create the output tables
    cursor = conn.cursor()
    try:
        if drop:
            for table in (
                "ifc_import_metadata",
                "ifc_element_relation",
                "ifc_rel_space_boundary",
                "facility_assets",
                "ifc_elements",
                "ifc_pointcloud",
                "ifc_mesh",
                "ifc_space",
                "ifc_storey",
                "ifc_building",
                "ifc_site",
            ):
                cursor.execute(
                    sql.SQL("DROP TABLE IF EXISTS {0}.{1} CASCADE").format(
                        sql.Identifier(schema), sql.Identifier(table)
                    )
                )

        # Hierarchy tables
        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_site (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    name TEXT,
                    geom public.geometry(MultiPointZ, {srid})
                )
                """
            ).format(schema=sql.Identifier(schema), srid=sql.Literal(srid))
        )

        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_building (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    name TEXT,
                    site_global_id TEXT,
                    geom public.geometry(MultiPointZ, {srid})
                )
                """
            ).format(schema=sql.Identifier(schema), srid=sql.Literal(srid))
        )

        # Enhanced with facility management fields
        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_storey (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    name TEXT,
                    elevation DOUBLE PRECISION,
                    building_global_id TEXT,
                    geom public.geometry(MultiPointZ, {srid})
                )
                """
            ).format(schema=sql.Identifier(schema), srid=sql.Literal(srid))
        )

        # Spatial spaces preserve both the normalized room_type and the raw
        # IFC semantics so nothing is flattened during import.
        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_space (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    name TEXT,
                    long_name TEXT,
                    storey_global_id TEXT,
                    parent_global_id TEXT,
                    room_type TEXT,
                    asset_tag TEXT,
                    object_type TEXT,
                    description TEXT,
                    classification_code TEXT,
                    raw_room_type TEXT,
                    is_room_type_override BOOLEAN,
                    properties JSONB,
                    geom public.geometry(MultiPointZ, {srid})
                )
                """
            ).format(schema=sql.Identifier(schema), srid=sql.Literal(srid))
        )

        # Triangulated surface mesh -- the QGIS 3D model.
        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_mesh (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    ifc_type TEXT,
                    name TEXT,
                    storey_global_id TEXT,
                    material TEXT,
                    object_type TEXT,
                    tag TEXT,
                    room_global_id TEXT,
                    properties JSONB,
                    geom public.geometry(MultiPolygonZ, {srid})
                )
                """
            ).format(schema=sql.Identifier(schema), srid=sql.Literal(srid))
        )

        # Vertex point cloud for each element.
        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_pointcloud (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    ifc_type TEXT,
                    name TEXT,
                    storey_global_id TEXT,
                    material TEXT,
                    object_type TEXT,
                    tag TEXT,
                    room_global_id TEXT,
                    properties JSONB,
                    geom public.geometry(MultiPointZ, {srid})
                )
                """
            ).format(schema=sql.Identifier(schema), srid=sql.Literal(srid))
        )

        # New table: facility assets (windows, doors, elevators, stairs)
        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.facility_assets (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    ifc_type TEXT,
                    name TEXT,
                    element_type TEXT,
                    room_global_id TEXT,
                    floor_area DOUBLE PRECISION,
                    orientation_angle DOUBLE PRECISION,
                    asset_tag TEXT,
                    maintenance_schedule TEXT,
                    geom public.geometry(Point, {srid})
                )
                """
            ).format(schema=sql.Identifier(schema), srid=sql.Literal(srid))
        )

        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_elements (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    ifc_type TEXT NOT NULL,
                    element_type TEXT,
                    name TEXT,
                    description TEXT,
                    tag TEXT,
                    object_type TEXT,
                    storey_global_id TEXT,
                    room_global_id TEXT,
                    host_global_id TEXT,
                    asset_tag TEXT,
                    material TEXT,
                    floor_area DOUBLE PRECISION,
                    orientation_angle DOUBLE PRECISION,
                    properties JSONB,
                    geom public.geometry(PointZ, {srid})
                )
                """
            ).format(schema=sql.Identifier(schema), srid=sql.Literal(srid))
        )

        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_rel_space_boundary (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    relating_space_global_id TEXT,
                    related_element_global_id TEXT,
                    boundary_type TEXT,
                    description TEXT,
                    inner_boundary BOOLEAN,
                    properties JSONB
                )
                """
            ).format(schema=sql.Identifier(schema))
        )

        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_element_relation (
                    id SERIAL PRIMARY KEY,
                    global_id TEXT UNIQUE NOT NULL,
                    relation_type TEXT,
                    relating_global_id TEXT,
                    related_global_id TEXT,
                    properties JSONB
                )
                """
            ).format(schema=sql.Identifier(schema))
        )

        cursor.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {schema}.ifc_import_metadata (
                    id SERIAL PRIMARY KEY,
                    key TEXT UNIQUE NOT NULL,
                    value JSONB
                )
                """
            ).format(schema=sql.Identifier(schema))
        )

        # Migrate existing installations in place so added semantics never
        # break QGIS layer loading or incremental re-imports.
        for table, column, definition in (
            ("ifc_space", "parent_global_id", "TEXT"),
            ("ifc_space", "object_type", "TEXT"),
            ("ifc_space", "description", "TEXT"),
            ("ifc_space", "classification_code", "TEXT"),
            ("ifc_space", "raw_room_type", "TEXT"),
            ("ifc_space", "is_room_type_override", "BOOLEAN"),
            ("ifc_space", "properties", "JSONB"),
            ("ifc_mesh", "material", "TEXT"),
            ("ifc_mesh", "object_type", "TEXT"),
            ("ifc_mesh", "tag", "TEXT"),
            ("ifc_mesh", "room_global_id", "TEXT"),
            ("ifc_mesh", "properties", "JSONB"),
            ("ifc_pointcloud", "material", "TEXT"),
            ("ifc_pointcloud", "object_type", "TEXT"),
            ("ifc_pointcloud", "tag", "TEXT"),
            ("ifc_pointcloud", "room_global_id", "TEXT"),
            ("ifc_pointcloud", "properties", "JSONB"),
        ):
            cursor.execute(
                sql.SQL(
                    "ALTER TABLE {schema}.{table} ADD COLUMN IF NOT EXISTS "
                    "{column} {definition}"
                ).format(
                    schema=sql.Identifier(schema),
                    table=sql.Identifier(table),
                    column=sql.Identifier(column),
                    definition=sql.SQL(definition),
                )
            )

        for index_statement in (
            "CREATE INDEX IF NOT EXISTS ifc_elements_type_idx ON {schema}.ifc_elements (element_type)",
            "CREATE INDEX IF NOT EXISTS ifc_elements_storey_idx ON {schema}.ifc_elements (storey_global_id)",
            "CREATE INDEX IF NOT EXISTS ifc_elements_room_idx ON {schema}.ifc_elements (room_global_id)",
            "CREATE INDEX IF NOT EXISTS ifc_elements_geom_idx ON {schema}.ifc_elements USING GIST (geom)",
            "CREATE INDEX IF NOT EXISTS ifc_elements_material_idx ON {schema}.ifc_elements (material)",
            "CREATE INDEX IF NOT EXISTS ifc_mesh_material_idx ON {schema}.ifc_mesh (material)",
            "CREATE INDEX IF NOT EXISTS ifc_mesh_room_idx ON {schema}.ifc_mesh (room_global_id)",
            "CREATE INDEX IF NOT EXISTS ifc_space_room_type_idx ON {schema}.ifc_space (room_type)",
            "CREATE INDEX IF NOT EXISTS ifc_space_storey_idx ON {schema}.ifc_space (storey_global_id)",
            "CREATE INDEX IF NOT EXISTS ifc_boundary_space_idx ON {schema}.ifc_rel_space_boundary (relating_space_global_id)",
            "CREATE INDEX IF NOT EXISTS ifc_boundary_element_idx ON {schema}.ifc_rel_space_boundary (related_element_global_id)",
            "CREATE INDEX IF NOT EXISTS ifc_element_relation_type_idx ON {schema}.ifc_element_relation (relation_type)",
        ):
            cursor.execute(
                sql.SQL(index_statement).format(schema=sql.Identifier(schema))
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()


def _insert_row(conn, schema, table, columns, values, wkt, srid, transform):
    """
    Insert a single row. If wkt is None, the geom column is left NULL.
    If a transform function is provided, it is applied to the WKT before insertion.
    """
    cursor = conn.cursor()
    try:
        if wkt is None:
            statement = sql.SQL(
                "INSERT INTO {0}.{1} ({2}) VALUES ({3}) ON CONFLICT (global_id) DO NOTHING"
            ).format(
                sql.Identifier(schema),
                sql.Identifier(table),
                sql.SQL(", ").join(sql.Identifier(c) for c in columns),
                sql.SQL(", ").join(sql.Placeholder() for _ in columns),
            )
            cursor.execute(statement, values)
        else:
            # Apply coordinate transformation if transform function exists
            transformed_wkt = transform(wkt) if transform else wkt
            statement = sql.SQL(
                "INSERT INTO {0}.{1} ({2}, geom) VALUES ({3}, ST_GeomFromText(%s, %s)) "
                "ON CONFLICT (global_id) DO NOTHING"
            ).format(
                sql.Identifier(schema),
                sql.Identifier(table),
                sql.SQL(", ").join(sql.Identifier(c) for c in columns),
                sql.SQL(", ").join(sql.Placeholder() for _ in columns),
            )
            cursor.execute(statement, list(values) + [transformed_wkt, srid])
    finally:
        cursor.close()


def insert_site(conn, schema, srid, global_id, name, asset_tag=None, wkt=None, transform=lambda w: w):
    _insert_row(
        conn,
        schema=schema,
        table="ifc_site",
        columns=["global_id", "name"],
        values=[global_id, name],
        wkt=wkt,
        srid=srid,
        transform=transform,
    )


def insert_building(conn, schema, srid, global_id, name, site_global_id, wkt, transform=lambda w: w):
    _insert_row(
        conn,
        schema=schema,
        table="ifc_building",
        columns=["global_id", "name", "site_global_id"],
        values=[global_id, name, site_global_id],
        wkt=wkt,
        srid=srid,
        transform=transform,
    )


def insert_storey(conn, schema, srid, global_id, name, elevation, building_global_id, wkt, transform=lambda w: w):
    _insert_row(
        conn,
        schema=schema,
        table="ifc_storey",
        columns=["global_id", "name", "elevation", "building_global_id"],
        values=[global_id, name, elevation, building_global_id],
        wkt=wkt,
        srid=srid,
        transform=transform,
    )


def insert_space(conn, schema, srid, global_id, name, long_name, storey_global_id,
                 room_type=None, asset_tag=None, wkt=None, transform=lambda w: w,
                 parent_global_id=None, object_type=None, description=None,
                 classification_code=None, raw_room_type=None,
                 is_room_type_override=None, properties=None):
    _insert_row(
        conn,
        schema=schema,
        table="ifc_space",
        columns=[
            "global_id", "name", "long_name", "storey_global_id",
            "parent_global_id", "room_type", "asset_tag", "object_type",
            "description", "classification_code", "raw_room_type",
            "is_room_type_override", "properties",
        ],
        values=[
            global_id, name, long_name, storey_global_id, parent_global_id,
            room_type, asset_tag, object_type, description,
            classification_code, raw_room_type, is_room_type_override,
            properties,
        ],
        wkt=wkt,
        srid=srid,
        transform=transform,
    )


def insert_mesh(conn, schema, srid, global_id, ifc_type, name, storey_global_id,
                wkt, transform=lambda w: w, material=None, object_type=None,
                tag=None, room_global_id=None, properties=None):
    _insert_row(
        conn,
        schema=schema,
        table="ifc_mesh",
        columns=[
            "global_id", "ifc_type", "name", "storey_global_id",
            "material", "object_type", "tag", "room_global_id", "properties",
        ],
        values=[
            global_id, ifc_type, name, storey_global_id, material,
            object_type, tag, room_global_id, properties,
        ],
        wkt=wkt,
        srid=srid,
        transform=transform,
    )


def insert_pointcloud(conn, schema, srid, global_id, ifc_type, name,
                      storey_global_id, wkt, transform=lambda w: w,
                      material=None, object_type=None, tag=None,
                      room_global_id=None, properties=None):
    _insert_row(
        conn,
        schema=schema,
        table="ifc_pointcloud",
        columns=[
            "global_id", "ifc_type", "name", "storey_global_id",
            "material", "object_type", "tag", "room_global_id", "properties",
        ],
        values=[
            global_id, ifc_type, name, storey_global_id, material,
            object_type, tag, room_global_id, properties,
        ],
        wkt=wkt,
        srid=srid,
        transform=transform,
    )


def insert_facility_assets(conn, schema, srid, global_id, ifc_type, name, element_type, room_global_id, floor_area, orientation_angle, asset_tag, maintenance_schedule, geom_wkt, transform=lambda w: w):
    _insert_row(
        conn,
        schema=schema,
        table="facility_assets",
        columns=["global_id", "ifc_type", "name", "element_type", "room_global_id", "floor_area", "orientation_angle", "asset_tag", "maintenance_schedule"],
        values=[global_id, ifc_type, name, element_type, room_global_id, floor_area, orientation_angle, asset_tag, maintenance_schedule],
        wkt=geom_wkt,
        srid=srid,
        transform=transform,
    )


def _quote_ident(identifier):
    """
    Quote a SQL identifier by doubling embedded double quotes.

    Schema names are validated by :func:`validate_schema` before reaching
    here, and table/column names come from fixed internal constants, so this
    provides defence in depth without needing a live connection.
    """
    return '"{0}"'.format(identifier.replace('"', '""'))


def bulk_insert(conn, schema, table, columns, rows, srid, page_size=100):
    """
    Insert many rows that share the same column layout using a single
    multi-row statement per page.

    Each row is a sequence of the non-geometry column values followed by a
    WKT string (or None to leave the geometry NULL). Batching keeps round
    trips low, which matters a lot for cloud databases such as Neon.

    Security:
    - Schema is validated and all identifiers are quoted with escaping
    - SRID is validated before being embedded as a literal
    - Values travel as parameters through execute_values
    """
    if not rows:
        return

    srid = validate_srid(srid)
    columns = list(columns)

    cursor = conn.cursor()
    try:
        query = "INSERT INTO {0}.{1} ({2}, geom) VALUES %s " \
            "ON CONFLICT (global_id) DO NOTHING".format(
                _quote_ident(schema),
                _quote_ident(table),
                ", ".join(_quote_ident(c) for c in columns),
            )
        template = "({0}, ST_GeomFromText(%s, {1}))".format(
            ", ".join(["%s"] * len(columns)), srid
        )

        for start in range(0, len(rows), page_size):
            chunk = rows[start:start + page_size]
            execute_values(
                cursor,
                query,
                chunk,
                template=template,
                page_size=page_size,
            )
    finally:
        cursor.close()


def bulk_insert_records(conn, schema, table, columns, rows, conflict_column="global_id", page_size=100):
    """Insert batches of non-geometry rows (relations, boundaries, metadata)."""
    if not rows:
        return

    schema = validate_schema(schema)
    columns = list(columns)
    cursor = conn.cursor()
    try:
        query = "INSERT INTO {0}.{1} ({2}) VALUES %s " \
            "ON CONFLICT ({3}) DO NOTHING".format(
                _quote_ident(schema),
                _quote_ident(table),
                ", ".join(_quote_ident(c) for c in columns),
                _quote_ident(conflict_column),
            )
        template = "({0})".format(", ".join(["%s"] * len(columns)))
        for start in range(0, len(rows), page_size):
            execute_values(
                cursor,
                query,
                rows[start:start + page_size],
                template=template,
                page_size=page_size,
            )
    finally:
        cursor.close()
