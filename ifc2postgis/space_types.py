"""Per-space room classification shared by the parser, zoning, and QGIS dialog.

Keywords are matched against ``Name`` / ``LongName`` / ``ObjectType`` so a
multi-room IFC model keeps each ``IfcSpace``'s own classification instead of
being stamped with one building-wide room type.
"""

import re

DEFAULT_ROOM_TYPE = "Other"

ROOM_TYPE_CHOICES = (
    "Other",
    "Office",
    "Conference",
    "Restroom",
    "Corridor",
    "Lobby",
    "Storage",
    "Hall",
    "Classroom",
)

ROOM_TYPE_KEYWORDS = (
    ("washroom", "Restroom"),
    ("restroom", "Restroom"),
    ("toilet", "Restroom"),
    ("wc", "Restroom"),
    ("bath", "Restroom"),
    ("lavatory", "Restroom"),
    ("urinal", "Restroom"),
    ("shower", "Restroom"),
    ("corridor", "Corridor"),
    ("hallway", "Corridor"),
    ("passage", "Corridor"),
    ("aisle", "Corridor"),
    ("walkway", "Corridor"),
    ("foyer", "Corridor"),
    ("office", "Office"),
    ("staff", "Office"),
    ("admin", "Office"),
    ("reception", "Office"),
    ("studio", "Office"),
    ("lecture", "Classroom"),
    ("class", "Classroom"),
    ("lab", "Classroom"),
    ("workshop", "Classroom"),
    ("seminar", "Classroom"),
    ("conference", "Conference"),
    ("conf", "Conference"),
    ("meeting", "Conference"),
    ("boardroom", "Conference"),
    ("lobby", "Lobby"),
    ("atrium", "Lobby"),
    ("lounge", "Lobby"),
    ("waiting", "Lobby"),
    ("storage", "Storage"),
    ("store", "Storage"),
    ("closet", "Storage"),
    ("janitor", "Storage"),
    ("server", "Storage"),
    ("mechanical", "Storage"),
    ("electrical", "Storage"),
    ("utility", "Storage"),
    ("hall", "Hall"),
)


def space_label(product):
    """Return the best human-readable label for an ``IfcSpace``."""
    name = getattr(product, "Name", None)
    long_name = getattr(product, "LongName", None)
    label = (name or long_name or u"Unnamed").strip() or u"Unnamed"
    return label


def space_label_parts(product):
    """Return all label parts used for keyword-based classification."""
    parts = []
    for attr in ("Name", "LongName", "ObjectType"):
        value = getattr(product, attr, None)
        if value:
            parts.append(str(value).strip())
    return parts


def match_room_type(label):
    """Return the room category inferred from a space label, or None."""
    text = u" ".join(part for part in label.split() if part).lower()
    if not text:
        return None
    for keyword, category in ROOM_TYPE_KEYWORDS:
        if re.search(r"(?<![a-z])" + re.escape(keyword), text):
            return category
    return None


def infer_space_room_type(
    product,
    room_override=None,
    default_room_type=None,
    is_corridor=False,
    auto_detect=True,
):
    """Resolve the room type for a single IFC space.

    Resolution order:
      1. Explicit per-space override (review table / caller).
      2. When auto-detection is disabled, ``default_room_type`` applies to all
         spaces.
      3. The space's own IFC ``RoomType`` attribute.
      4. Keyword match against ``Name`` / ``LongName`` / ``ObjectType``.
      5. ``default_room_type`` as the fallback for unmatched spaces.
      6. Legacy ``is_corridor`` fallback, then ``Other``.
    """
    if room_override:
        return str(room_override).strip()
    if not auto_detect and default_room_type:
        return str(default_room_type).strip()

    ifc_room_type = getattr(product, "RoomType", None)
    if ifc_room_type and str(ifc_room_type).strip():
        return str(ifc_room_type).strip()

    inferred = match_room_type(u" ".join(space_label_parts(product)))
    if inferred:
        return inferred

    if default_room_type and str(default_room_type).strip():
        return str(default_room_type).strip()
    if is_corridor:
        return "Corridor"
    return DEFAULT_ROOM_TYPE


def resolve_room_overrides(product, room_overrides=None):
    """Look up a per-space override by GlobalId or by space label."""
    if not room_overrides:
        return None
    global_id = getattr(product, "GlobalId", None)
    if global_id and global_id in room_overrides:
        return room_overrides[global_id]
    lowered = {
        key.lower(): value
        for key, value in room_overrides.items()
        if isinstance(key, str)
    }
    for part in (space_label(product),) + tuple(space_label_parts(product)):
        if part in room_overrides:
            return room_overrides[part]
        if part.lower() in lowered:
            return lowered[part.lower()]
    return None


def scan_ifc_spaces(ifc_file, default_room_type=None):
    """Return unique ``IfcSpace`` labels with their inferred room types."""
    import ifcopenshell

    ifc = ifcopenshell.open(ifc_file)
    mappings = {}
    for space in ifc.by_type("IfcSpace"):
        label = space_label(space)
        key = label.lower()
        if key not in mappings:
            mappings[key] = {
                "label": label,
                "room_type": infer_space_room_type(
                    space, default_room_type=default_room_type
                ),
            }
    return [mappings[key] for key in sorted(mappings)]
