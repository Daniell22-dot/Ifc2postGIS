# -*- coding: utf-8 -*-
"""Zoning and room analysis tools for ifc2postgis-QGIS."""

from collections import Counter


def _load_space_types():
    try:
        from .core import space_types
        return space_types
    except ImportError:
        import importlib.util
        import pathlib

        path = pathlib.Path(__file__).resolve().parent / "core" / "space_types.py"
        spec = importlib.util.spec_from_file_location("ifc2postgis_space_types", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


_SPACE_TYPES = _load_space_types()


def analyze_spaces(ifc_file, db_url=None, schema=None, srid=None,
                   default_room_type=None):
    """Analyze IfcSpace elements in any IFC dataset.

    Each space is classified with the same resolution order used by the
    parser (IFC RoomType, then Name / LongName / ObjectType keywords, then
    ``default_room_type``). Unique labels are also returned so the dialog
    can show a reviewable ``IFC Space Name -> Mapped Room Type`` table.

    ``db_url``, ``schema`` and ``srid`` are kept for backwards compatibility;
    analysis reads only the IFC file.

    Parameters:
        ifc_file: Path to the IFC file
        db_url: Unused (kept for backwards compatibility)
        schema: Unused (kept for backwards compatibility)
        srid: Unused (kept for backwards compatibility)
        default_room_type: Fallback for spaces with no detectable type

    Returns:
        Dictionary with the space list, unique label -> room type mappings,
        and name/type statistics.

    Raises:
        RuntimeError: if the IFC file cannot be opened.
    """
    import ifcopenshell

    try:
        ifc = ifcopenshell.open(ifc_file)
    except Exception as exc:
        raise RuntimeError(u"Cannot open IFC file: {0}".format(str(exc))) from exc

    space_types = _SPACE_TYPES
    spaces = []
    labels = []
    room_types = []
    mappings = {}

    for space in ifc.by_type("IfcSpace"):
        label = space_types.space_label(space)
        room_type = space_types.infer_space_room_type(
            space, default_room_type=default_room_type
        )
        spaces.append(
            {
                "global_id": getattr(space, "GlobalId", None),
                "name": getattr(space, "Name", None),
                "long_name": getattr(space, "LongName", None),
                "object_type": getattr(space, "ObjectType", None),
                "label": label,
                "room_type": room_type,
            }
        )
        labels.append(label)
        room_types.append(room_type)
        key = label.lower()
        if key not in mappings:
            mappings[key] = {"label": label, "room_type": room_type}

    return {
        "spaces": spaces,
        "space_mappings": [mappings[key] for key in sorted(mappings)],
        "room_stats": {
            "total_spaces": len(spaces),
            "by_type": dict(Counter(room_types)),
            "by_name": dict(Counter(labels)),
        },
    }
