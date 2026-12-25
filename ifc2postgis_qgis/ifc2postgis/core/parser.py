"""
IFC parsing and geometry extraction.

This module opens the IFC file with IfcOpenShell, walks the spatial
hierarchy, extracts geometry for each element in world coordinates, and
hands the results to the database module for insertion.

Three geometry flavours are produced:

* Mesh / 3D model  -> ``MULTIPOLYGON Z`` built from the triangulated face
  buffer. Each triangle is stored as a closed polygon, which QGIS renders
  as a solid surface in both the 2D map and the 3D map view.
* Point cloud      -> ``MULTIPOINT Z`` built from the vertex buffer.
* Spatial outline  -> ``MULTIPOINT Z`` for the site/building/storey/space
  hierarchy tables (kept for backwards compatibility).

Everything is expressed in world coordinates, so no additional
transformation is required before insertion into PostGIS.
"""

import os

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element
from psycopg2.extras import Json

from .database import (
    connect,
    create_schema,
    bulk_insert,
    get_transform_function,
)
from .space_types import infer_space_room_type, resolve_room_overrides
from .transform import RigidTransform


def build_geometry_settings():
    """
    Return an IfcOpenShell geometry settings object configured to emit
    world coordinates. Using world coordinates means each vertex is
    already placed relative to the IFC project origin, so no additional
    transformation is required before insertion into PostGIS.
    """
    settings = ifcopenshell.geom.settings()
    # The string form works across IfcOpenShell versions. Some releases
    # also expose a constant named USE_WORLD_COORDS.
    settings.set("use-world-coords", True)
    return settings


def _fmt(value):
    """
    Format a coordinate for WKT.

    Six decimal places is roughly micrometre precision for projected
    coordinates and well within IFC modelling tolerance, while trailing
    zeros are trimmed to keep the generated WKT compact.
    """
    text = "{0:.6f}".format(float(value))
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def verts_to_multipoint_wkt(verts, unique=True, transform=None):
    """
    Convert a flat IfcOpenShell vertex buffer (x, y, z, x, y, z, ...) into
    a ``MULTIPOINT Z`` WKT string.

    Parameters:
        verts: flat sequence of coordinates.
        unique: when True, duplicate vertices are removed (a triangulated
                mesh repeats most vertices, so this keeps point clouds small).
        transform: optional rigid transform with an ``apply(x, y, z)`` method.

    Returns:
        A ``MULTIPOINT Z`` WKT string, or None when there are no vertices.
    """
    if not verts:
        return None

    seen = set()
    points = []
    for i in range(0, len(verts) - 2, 3):
        x, y, z = verts[i], verts[i + 1], verts[i + 2]
        if transform is not None:
            x, y, z = transform.apply(x, y, z)
        if unique:
            key = (x, y, z)
            if key in seen:
                continue
            seen.add(key)
        points.append("({0} {1} {2})".format(_fmt(x), _fmt(y), _fmt(z)))

    if not points:
        return None
    return "MULTIPOINT Z ({0})".format(", ".join(points))


def verts_faces_to_multipolygon_wkt(verts, faces, transform=None):
    """
    Convert IfcOpenShell vertex and triangle-index buffers into a
    ``MULTIPOLYGON Z`` WKT string.

    ``faces`` is a flat list of triangle vertex indices (i, j, k, i, j, k,
    ...). Each triangle becomes one closed polygon so the result is a valid
    surface mesh that QGIS can render and that PostGIS can store.

    Parameters:
        verts: flat vertex buffer.
        faces: flat triangle-index buffer.
        transform: optional rigid transform with an ``apply(x, y, z)`` method.

    Returns:
        A ``MULTIPOLYGON Z`` WKT string, or None when no usable triangles
        are present.
    """
    if not verts or not faces:
        return None

    vertex_count = len(verts) // 3
    polygons = []
    cache = {}

    def transformed(index):
        if index not in cache:
            base = index * 3
            x, y, z = verts[base], verts[base + 1], verts[base + 2]
            if transform is not None:
                x, y, z = transform.apply(x, y, z)
            cache[index] = "{0} {1} {2}".format(_fmt(x), _fmt(y), _fmt(z))
        return cache[index]

    for i in range(0, len(faces) - 2, 3):
        a, b, c = faces[i], faces[i + 1], faces[i + 2]
        if a >= vertex_count or b >= vertex_count or c >= vertex_count:
            continue
        if a == b or b == c or a == c:
            continue

        pa, pb, pc = transformed(a), transformed(b), transformed(c)
        polygons.append("(({0}, {1}, {2}, {0}))".format(pa, pb, pc))

    if not polygons:
        return None
    return "MULTIPOLYGON Z ({0})".format(", ".join(polygons))


def element_geometry(element, settings, transform=None):
    """
    Extract both the mesh and the point cloud for a single IFC element.

    Parameters:
        element: IfcOpenShell element.
        settings: IfcOpenShell geometry settings.
        transform: optional rigid transform applied before WKT generation.

    Returns:
        A dict with ``mesh`` and ``points`` WKT strings. Either value may be
        None when that representation is unavailable.
    """
    result = {"mesh": None, "points": None}

    if not getattr(element, "Representation", None):
        return result

    try:
        shape = ifcopenshell.geom.create_shape(settings, element)
    except Exception:
        return result

    geometry = shape.geometry
    verts = geometry.verts
    faces = getattr(geometry, "faces", None)

    result["points"] = verts_to_multipoint_wkt(verts, transform=transform)
    result["mesh"] = verts_faces_to_multipolygon_wkt(
        verts, faces, transform=transform
    )
    return result


def element_to_wkt(element, settings, transform=None):
    """
    Convert one IFC element into a ``MULTIPOINT Z`` WKT string.

    Kept for backwards compatibility with earlier releases. New code should
    use :func:`element_geometry` to obtain both the mesh and point cloud.

    Returns:
        A ``MULTIPOINT Z`` WKT string, or None if the element has no
        geometry representation.
    """
    return element_geometry(element, settings, transform=transform)["points"]


def find_parent_global_id(element):
    """
    Return the GlobalId of the element that aggregates the given element,
    or None if no aggregating parent exists.
    """
    try:
        parent = ifcopenshell.util.element.get_aggregate(element)
    except Exception:
        parent = None

    if parent is not None and getattr(parent, "GlobalId", None):
        return parent.GlobalId
    return None


def find_container_global_id(element):
    """
    Return the GlobalId of the spatial container (storey, space, ...) that
    holds the element, falling back to the aggregating parent.

    Products are usually linked to a storey through
    ``IfcRelContainedInSpatialStructure`` rather than ``IfcRelAggregates``,
    so aggregation alone leaves most elements without a parent.
    """
    try:
        container = ifcopenshell.util.element.get_container(element)
    except Exception:
        container = None

    if container is not None and getattr(container, "GlobalId", None):
        return container.GlobalId
    return find_parent_global_id(element)


def _geometry_thread_count():
    """Return a sensible thread count for the geometry iterator."""
    try:
        return max(1, min(os.cpu_count() or 1, 8))
    except Exception:
        return 4


SPATIAL_TABLES = {
    "IfcSite": ("ifc_site", ["global_id", "name"]),
    "IfcBuilding": ("ifc_building", ["global_id", "name", "site_global_id"]),
    "IfcBuildingStorey": (
        "ifc_storey",
        ["global_id", "name", "elevation", "building_global_id"],
    ),
    "IfcSpace": ("ifc_space", ["global_id", "name", "long_name", "storey_global_id", "room_type", "asset_tag"]),
    "IfcCorridor": ("ifc_space", ["global_id", "name", "long_name", "storey_global_id", "room_type", "asset_tag"]),
}
MESH_TABLE = ("ifc_mesh", ["global_id", "ifc_type", "name", "storey_global_id"])
POINTCLOUD_TABLE = (
    "ifc_pointcloud",
    ["global_id", "ifc_type", "name", "storey_global_id"],
)


def _spatial_row(
    product,
    points_wkt,
    room_type=None,
    asset_tag=None,
    room_overrides=None,
    default_room_type=None,
    is_corridor=False,
    auto_detect=True,
):
    """
    Build ``(table, columns, values)`` for one spatial-hierarchy element,
    or None when the element has no GlobalId.

    ``values`` contains the non-geometry columns followed by the geometry
    WKT, which is the layout expected by :class:`_RowBuffer`.
    """
    global_id = getattr(product, "GlobalId", None)
    if not global_id:
        return None

    ifc_type = product.is_a()

    if ifc_type == "IfcSite":
        values = [global_id, product.Name or "", points_wkt]
    elif ifc_type == "IfcBuilding":
        values = [
            global_id,
            product.Name or "",
            find_parent_global_id(product),
            points_wkt,
        ]
    elif ifc_type == "IfcBuildingStorey":
        elevation = getattr(product, "Elevation", None)
        values = [
            global_id,
            product.Name or "",
            float(elevation) if elevation is not None else None,
            find_parent_global_id(product),
            points_wkt,
        ]
    elif ifc_type in ("IfcSpace", "IfcCorridor"):
        override = resolve_room_overrides(product, room_overrides) or room_type
        effective_room_type = infer_space_room_type(
            product,
            room_override=override,
            default_room_type=default_room_type,
            is_corridor=is_corridor,
            auto_detect=auto_detect,
        )
        effective_asset_tag = getattr(product, "AssetTag", None) or asset_tag or ""
        values = [
            global_id,
            product.Name or "",
            getattr(product, "LongName", "") or "",
            find_parent_global_id(product),
            effective_room_type,
            effective_asset_tag,
            points_wkt,
        ]
    else:
        return None

    table, columns = SPATIAL_TABLES[ifc_type]
    return table, columns, values


class _RowBuffer:
    """Accumulate rows per table and flush them in batches."""

    def __init__(self, conn, schema, srid, transform=lambda w: w, flush_size=100):
        self.conn = conn
        self.schema = schema
        self.srid = srid
        self.transform = transform
        self.flush_size = flush_size
        self._tables = {}

    def add(self, table, columns, values):
        entry = self._tables.get(table)
        if entry is None:
            entry = {"columns": columns, "rows": []}
            self._tables[table] = entry
        # Apply transform to the WKT value (last column) if present
        transformed_values = list(values)
        if len(transformed_values) > 0 and transformed_values[-1] is not None:
            transformed_values[-1] = self.transform(transformed_values[-1])
        entry["rows"].append(tuple(transformed_values))
        if len(entry["rows"]) >= self.flush_size:
            self._flush(table)

    def _flush(self, table):
        entry = self._tables.get(table)
        if not entry or not entry["rows"]:
            return
        bulk_insert(
            self.conn,
            schema=self.schema,
            table=table,
            columns=entry["columns"],
            rows=entry["rows"],
            srid=self.srid,
        )
        entry["rows"] = []

    def flush(self):
        for table in self._tables:
            self._flush(table)


def process_ifc(file_path, db_url, srid, schema, drop_tables, transform=None,
                room_type=None, asset_tag=None, is_corridor=False, source_srid=0,
                geo_transform=None, room_overrides=None, default_room_type=None,
                auto_detect=True):
    """
    Read the IFC file, extract the spatial hierarchy and per-element
    geometry, and write rows to PostGIS.

    Geometry is produced with IfcOpenShell's multithreaded iterator, which
    is substantially faster than calling ``create_shape`` once per element
    for large models.

    A transform function may be provided to convert geometry WKT from the
    IFC model's source CRS to the target PostGIS SRID. If no transform is
    provided (default identity), geometry is inserted as-is.

    A ``geo_transform`` may be provided to translate, rotate and scale the
    source vertices before WKT generation. It is typically a
    :class:`~ifc2postgis.transform.RigidTransform` instance or its dict form.

    Additional parameters for facility management:
        room_type: optional legacy room classification override applied to all
            spaces; leave as None to preserve per-space IFC classifications.
        asset_tag: fallback asset tag for spaces without their own IFC AssetTag.
        is_corridor: legacy fallback classification when no IFC room type or
            keyword matches; never overwrites detected space types.
        room_overrides: mapping of IFC GlobalId or space label to room type,
            used for per-space overrides chosen in the review table.
        default_room_type: fallback room type for unmatched spaces, or the
            uniform room type when ``auto_detect`` is False.
        auto_detect: when True, infer each space's room type from IFC
            attributes and Name/LongName/ObjectType keywords.

    Parameters:
        file_path: path to the input IFC file.
        db_url: PostgreSQL connection string.
        srid: integer SRID for the geometry columns.
        schema: target schema name.
        drop_tables: if True, drop and recreate the tables first.
        transform: function that takes WKT string and returns transformed WKT.
            When omitted, one is built from ``source_srid`` and ``srid``.
        room_type: optional legacy room classification override.
        asset_tag: fallback asset tracking identifier string.
        is_corridor: legacy corridor fallback for unmatched spaces.
        source_srid: SRID of the source IFC coordinates. Used only when no
            explicit ``transform`` or ``geo_transform`` is supplied.
        geo_transform: rigid transform applied to source vertices.
    """
    if geo_transform is not None:
        geo_transform = RigidTransform.from_dict(geo_transform)
        effective_source_srid = 0
        if transform is None:
            transform = lambda wkt: wkt
    else:
        effective_source_srid = source_srid
        if transform is None:
            transform = get_transform_function(from_srid=source_srid, to_srid=srid)

    ifc_file = ifcopenshell.open(file_path)
    settings = build_geometry_settings()
    conn = connect(db_url)

    spatial_types = (
        "IfcSite",
        "IfcBuilding",
        "IfcBuildingStorey",
        "IfcSpace",
        "IfcCorridor",
    )
    seen_spatial = set()

    try:
        create_schema(
            conn,
            schema=schema,
            srid=srid,
            drop=drop_tables,
            from_srid=effective_source_srid,
        )
        buffer = _RowBuffer(conn, schema, srid, transform=transform)

        iterator = ifcopenshell.geom.iterator(
            settings, ifc_file, _geometry_thread_count()
        )

        if iterator.initialize():
            while True:
                try:
                    shape = iterator.get()
                except Exception:
                    shape = None

                if shape is not None:
                    product = getattr(shape, "product", None)
                    if product is not None and getattr(product, "GlobalId", None):
                        geometry = shape.geometry
                        verts = geometry.verts
                        faces = getattr(geometry, "faces", None)

                        points_wkt = verts_to_multipoint_wkt(
                            verts, transform=geo_transform
                        )
                        mesh_wkt = verts_faces_to_multipolygon_wkt(
                            verts, faces, transform=geo_transform
                        )

                        ifc_type = product.is_a()
                        global_id = product.GlobalId
                        name = getattr(product, "Name", "") or ""

                        # Spatial hierarchy tables use the vertex cloud.
                        if ifc_type in spatial_types:
                            seen_spatial.add(global_id)
                            spatial = _spatial_row(
                                product,
                                points_wkt,
                                room_type=room_type,
                                asset_tag=asset_tag,
                                room_overrides=room_overrides,
                                default_room_type=default_room_type,
                                is_corridor=is_corridor,
                                auto_detect=auto_detect,
                            )
                            if spatial is not None:
                                buffer.add(*spatial)

                        storey_global_id = find_container_global_id(product)
                        element_values = (
                            global_id,
                            ifc_type,
                            name,
                            storey_global_id,
                        )

                        if mesh_wkt is not None:
                            buffer.add(
                                MESH_TABLE[0],
                                MESH_TABLE[1],
                                element_values + (mesh_wkt,),
                            )

                        if points_wkt is not None:
                            buffer.add(
                                POINTCLOUD_TABLE[0],
                                POINTCLOUD_TABLE[1],
                                element_values + (points_wkt,),
                            )

                if not iterator.next():
                    break

        # Backfill spatial elements that the geometry iterator skipped
        # because they have no representation, so the hierarchy stays
        # complete even for empty sites/buildings.
        for ifc_type in spatial_types:
            for product in ifc_file.by_type(ifc_type):
                global_id = getattr(product, "GlobalId", None)
                if not global_id or global_id in seen_spatial:
                    continue
                spatial = _spatial_row(
                    product,
                    None,
                    room_type=room_type,
                    asset_tag=asset_tag,
                    room_overrides=room_overrides,
                    default_room_type=default_room_type,
                    is_corridor=is_corridor,
                    auto_detect=auto_detect,
                )
                if spatial is not None:
                    buffer.add(*spatial)

        buffer.flush()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
