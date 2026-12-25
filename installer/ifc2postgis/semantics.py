"""Extract IFC semantics (property sets, materials, classifications, relations).

This module keeps the IFC meaning that geometry extraction alone discards:
property sets and quantities, material assignments, classification codes,
placement provenance, containment chains, space boundaries, and relationships.
All values are converted to JSON-safe structures for PostGIS ``JSONB`` columns.
"""

_MAX_DEPTH = 6


def _json_safe(value, _seen=None, _depth=0):
    """Convert IFC entities and containers into JSON-serialisable values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if _depth >= _MAX_DEPTH:
        return str(value)
    seen = set() if _seen is None else _seen
    ident = id(value)
    if ident in seen:
        return None
    seen = seen | {ident}

    if isinstance(value, dict):
        return {
            str(key): _json_safe(item, seen, _depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(item, seen, _depth + 1) for item in value]

    if hasattr(value, "get_info"):
        info = {}
        try:
            info = value.get_info() or {}
        except Exception:
            info = {}
        result = {
            "ifc_class": value.is_a() if hasattr(value, "is_a") else type(value).__name__
        }
        for key in ("GlobalId", "Name", "Identification", "Description"):
            attr = getattr(value, key, None)
            if isinstance(attr, (str, int, float, bool)):
                result[key] = attr
        for key, item in info.items():
            if isinstance(item, (str, int, float, bool)) and key not in result:
                result[key] = item
        return result
    return str(value)


def extract_placement(product):
    """Return JSON-safe provenance for an element's original IFC placement."""
    placement = getattr(product, "ObjectPlacement", None)
    if placement is None:
        return None
    info = {"ifc_class": placement.is_a()}
    rel_to = getattr(placement, "PlacementRelTo", None)
    if rel_to is not None:
        info["placement_rel_to"] = getattr(rel_to, "GlobalId", None)
    relative = getattr(placement, "RelativePlacement", None)
    location = getattr(relative, "Location", None)
    coordinates = getattr(location, "Coordinates", None)
    if coordinates is not None:
        info["coordinates"] = _json_safe(list(coordinates))
    if placement.is_a("IfcGridPlacement"):
        info["grid_reference"] = _json_safe(
            getattr(getattr(placement, "PlacementLocation", None), "GridReference", None)
        )
    return _json_safe(info)


def _numeric_pset_value(psets, keywords):
    for pset in psets.values():
        if not isinstance(pset, dict):
            continue
        for key, value in pset.items():
            if any(word in key.lower() for word in keywords):
                try:
                    return float(value)
                except (TypeError, ValueError):
                    continue
    return None


def _text_pset_value(psets, keywords):
    for pset in psets.values():
        if not isinstance(pset, dict):
            continue
        for key, value in pset.items():
            if any(word in key.lower() for word in keywords) and isinstance(value, str):
                return value
    return None


def extract_classifications(product):
    """Return classification references attached via ``HasAssociations``."""
    import ifcopenshell.util.classification

    try:
        references = ifcopenshell.util.classification.get_references(product) or ()
    except Exception:
        references = ()
    results = []
    for ref in references:
        code = getattr(ref, "Identification", None) or getattr(ref, "Name", None)
        name = getattr(ref, "Name", None)
        source = getattr(
            getattr(ref, "ReferencedSource", None), "Name", None
        )
        if code or name:
            results.append(
                {
                    "code": str(code) if code else None,
                    "name": str(name) if name else None,
                    "source": str(source) if source else None,
                }
            )
    return results


def extract_semantics(product, ifc_file=None):
    """Extract semantic metadata for one IFC product.

    Returns a dict with ``object_type``, ``description``, ``tag``, ``material``,
    ``classification_code``, ``element_type``, ``floor_area``,
    ``orientation_angle``, ``maintenance_schedule``, and JSON-safe
    ``properties`` containing ``ifc_class``, ``psets``, ``materials``,
    ``classifications``, and ``placement``.
    """
    import ifcopenshell.util.element

    psets = {}
    try:
        psets = ifcopenshell.util.element.get_psets(product, qtos_only=False) or {}
    except Exception:
        psets = {}

    materials = []
    try:
        mat = ifcopenshell.util.element.get_materials(product)
        if isinstance(mat, (list, tuple, set)):
            materials = [
                str(getattr(item, "Name", None) or item)
                for item in mat
                if item is not None
            ]
        elif mat is not None:
            materials = [str(getattr(mat, "Name", None) or mat)]
    except Exception:
        materials = []

    classifications = extract_classifications(product)
    predefined = getattr(product, "PredefinedType", None)
    object_type = getattr(product, "ObjectType", None)
    ifc_class = product.is_a()

    properties = {
        "ifc_class": ifc_class,
        "predefined_type": predefined,
        "psets": _json_safe(psets),
        "materials": materials,
        "classifications": _json_safe(classifications),
        "placement": extract_placement(product),
    }

    return {
        "object_type": object_type,
        "description": getattr(product, "Description", None),
        "tag": getattr(product, "Tag", None),
        "material": ", ".join(materials) or None,
        "classification_code": classifications[0]["code"] if classifications else None,
        "element_type": predefined or object_type or ifc_class,
        "floor_area": _numeric_pset_value(
            psets, ("floorarea", "grossarea", "netarea", "area")
        ),
        "orientation_angle": _numeric_pset_value(
            psets, ("orientationangle", "rotationangle")
        ),
        "maintenance_schedule": _text_pset_value(
            psets, ("maintenanceschedule", "maintenance")
        ),
        "properties": properties,
    }


def _is_a(element, ifc_type):
    """Safe ``is_a`` check that also tolerates lightweight stand-in objects."""
    check = getattr(element, "is_a", None)
    if check is None:
        return False
    try:
        return bool(check(ifc_type))
    except TypeError:
        try:
            return check() == ifc_type
        except Exception:
            return False


def _container_chain(element):
    """Yield the spatial containment chain from ``element`` upward."""
    import ifcopenshell.util.element

    current = element
    seen = set()
    while current is not None:
        global_id = getattr(current, "GlobalId", None)
        if global_id and global_id in seen:
            break
        if global_id:
            seen.add(global_id)
        yield current
        try:
            nxt = ifcopenshell.util.element.get_container(current)
        except Exception:
            nxt = None
        # Spatial elements such as IfcSpace report themselves as their own
        # container; follow aggregation (IfcRelAggregates) to reach the storey.
        if nxt is None or getattr(nxt, "GlobalId", None) == global_id:
            try:
                nxt = ifcopenshell.util.element.get_aggregate(current)
            except Exception:
                nxt = None
        current = nxt


def find_storey_global_id(element):
    """Resolve the containing ``IfcBuildingStorey`` via spatial structure."""
    fallback = None
    for node in _container_chain(element):
        global_id = getattr(node, "GlobalId", None)
        if global_id and fallback is None:
            fallback = global_id
        if _is_a(node, "IfcBuildingStorey"):
            return global_id
    return fallback


def find_space_global_id(element):
    """Resolve the containing ``IfcSpace`` via ``IfcRelContainedInSpatialStructure``."""
    for node in _container_chain(element):
        if _is_a(node, "IfcSpace") or _is_a(node, "IfcCorridor"):
            return getattr(node, "GlobalId", None)
    return None


def find_host_global_id(element):
    """Resolve the host element for openings or filling/decomposed elements."""
    for rel in getattr(element, "VoidsElements", []) or []:
        host = getattr(rel, "RelatingBuildingElement", None)
        if host is not None:
            return getattr(host, "GlobalId", None)
    for rel in getattr(element, "FillsVoids", []) or []:
        opening = getattr(rel, "RelatingOpeningElement", None)
        if opening is not None:
            host = find_host_global_id(opening)
            if host:
                return host
    import ifcopenshell.util.element

    try:
        parent = ifcopenshell.util.element.get_aggregate(element)
    except Exception:
        parent = None
    return getattr(parent, "GlobalId", None)


RELATION_TYPES = {
    "IfcRelContainedInSpatialStructure": ("RelatingStructure", "RelatedElements"),
    "IfcRelAggregates": ("RelatingObject", "RelatedObjects"),
    "IfcRelVoidsElement": ("RelatingBuildingElement", "RelatedOpeningElement"),
    "IfcRelFillsElement": ("RelatingOpeningElement", "RelatedBuildingElement"),
    "IfcRelAssignsToGroup": ("RelatingGroup", "RelatedObjects"),
}


def extract_element_relations(ifc_file):
    """Return normalized rows for IFC relationship objects."""
    rows = []
    for relation_type, (relating_attr, related_attr) in RELATION_TYPES.items():
        for rel in ifc_file.by_type(relation_type):
            relating = getattr(rel, relating_attr, None)
            related_items = getattr(rel, related_attr, None)
            if related_items is None:
                continue
            if not isinstance(related_items, (list, tuple)):
                related_items = [related_items]
            relating_gid = getattr(relating, "GlobalId", None)
            rel_gid = getattr(rel, "GlobalId", None)
            for item in related_items:
                related_gid = getattr(item, "GlobalId", None)
                if not related_gid and not relating_gid:
                    continue
                row_id = rel_gid or "{0}:{1}:{2}".format(
                    relation_type, relating_gid, related_gid
                )
                rows.append(
                    {
                        "global_id": row_id,
                        "relation_type": relation_type,
                        "relating_global_id": relating_gid,
                        "related_global_id": related_gid,
                        "properties": _json_safe(
                            {
                                "ifc_class": rel.is_a(),
                                "name": getattr(rel, "Name", None),
                                "description": getattr(rel, "Description", None),
                            }
                        ),
                    }
                )
    return rows


def extract_space_boundaries(ifc_file):
    """Return normalized ``IfcRelSpaceBoundary`` rows."""
    rows = []
    for rel in ifc_file.by_type("IfcRelSpaceBoundary"):
        space = getattr(rel, "RelatingSpace", None)
        element = getattr(rel, "RelatedBuildingElement", None)
        physical = getattr(rel, "PhysicalOrVirtualBoundary", None)
        internal = getattr(rel, "InternalOrExternalBoundary", None)
        boundary_type = " / ".join(
            str(part) for part in (physical, internal) if part
        ) or None
        rows.append(
            {
                "global_id": getattr(rel, "GlobalId", None)
                or "BOUNDARY:{0}:{1}".format(
                    getattr(space, "GlobalId", None),
                    getattr(element, "GlobalId", None),
                ),
                "relating_space_global_id": getattr(space, "GlobalId", None),
                "related_element_global_id": getattr(element, "GlobalId", None),
                "boundary_type": boundary_type,
                "description": getattr(rel, "Description", None),
                "inner_boundary": (
                    str(internal).upper() == "INTERNAL" if internal else None
                ),
                "properties": _json_safe(
                    {
                        "ifc_class": rel.is_a(),
                        "physical_or_virtual_boundary": physical,
                        "internal_or_external_boundary": internal,
                        "connection_geometry": getattr(rel, "ConnectionGeometry", None),
                    }
                ),
            }
        )
    return rows


def extract_map_conversion(ifc_file):
    """Return JSON-safe ``IfcMapConversion`` provenance, if present."""
    try:
        conversions = ifc_file.by_type("IfcMapConversion")
    except Exception:
        conversions = []
    return [
        _json_safe(
            {
                "source_crs": getattr(
                    getattr(conv, "SourceCRS", None), "Name", None
                ),
                "target_crs": getattr(
                    getattr(conv, "TargetCRS", None), "Name", None
                ),
                "eastings": getattr(conv, "Eastings", None),
                "northings": getattr(conv, "Northings", None),
                "orthogonal_height": getattr(conv, "OrthogonalHeight", None),
                "x_axis_abscissa": getattr(conv, "XAxisAbscissa", None),
                "x_axis_ordinate": getattr(conv, "XAxisOrdinate", None),
                "scale": getattr(conv, "Scale", None),
            }
        )
        for conv in conversions
    ]


def extract_metadata(ifc_file, srid, source_srid, transform_json=None,
                     classification_mode=None, import_tag=None,
                     space_overrides=None, row_counts=None):
    """Build key/value rows describing conversion and georeferencing lineage."""
    source_crs = (
        "EPSG:{0}".format(source_srid) if source_srid else "LOCAL (SRID 0)"
    )
    data = {
        "ifc_schema": getattr(ifc_file, "schema", None),
        "source_crs": source_crs,
        "source_srid": source_srid,
        "target_srid": srid,
        "transform_json": transform_json,
        "map_conversion": extract_map_conversion(ifc_file),
        "classification_mode": classification_mode,
        "import_tag": import_tag or None,
        "space_overrides": space_overrides or {},
        "row_counts": row_counts or {},
    }
    return {key: _json_safe(value) for key, value in data.items()}
