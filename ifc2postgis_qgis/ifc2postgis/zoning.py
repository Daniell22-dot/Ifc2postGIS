# -*- coding: utf-8 -*-
"""Zoning and room analysis tools for ifc2postgis-QGIS."""

from collections import Counter


def analyze_spaces(ifc_file, db_url=None, schema=None, srid=None):
    """Analyze IfcSpace elements in any IFC dataset.

    Spaces are grouped by their IFC Name, falling back to LongName and then
    to "Unnamed". No room-type vocabulary is assumed, so the results adapt
    to the vocabulary used by the loaded model.

    ``db_url``, ``schema`` and ``srid`` are kept for backwards compatibility;
    analysis reads only the IFC file.

    Parameters:
        ifc_file: Path to the IFC file
        db_url: Unused (kept for backwards compatibility)
        schema: Unused (kept for backwards compatibility)
        srid: Unused (kept for backwards compatibility)

    Returns:
        Dictionary with the space list and name-based statistics.

    Raises:
        RuntimeError: if the IFC file cannot be opened.
    """
    import ifcopenshell

    try:
        ifc = ifcopenshell.open(ifc_file)
    except Exception as exc:
        raise RuntimeError(u"Cannot open IFC file: {0}".format(str(exc))) from exc

    spaces = []
    labels = []
    for space in ifc.by_type("IfcSpace"):
        name = getattr(space, "Name", None)
        long_name = getattr(space, "LongName", None)
        label = (name or long_name or u"Unnamed").strip() or u"Unnamed"
        spaces.append(
            {
                "global_id": getattr(space, "GlobalId", None),
                "name": name,
                "long_name": long_name,
            }
        )
        labels.append(label)

    return {
        "spaces": spaces,
        "room_stats": {
            "total_spaces": len(spaces),
            "by_type": dict(Counter(labels)),
        },
    }
