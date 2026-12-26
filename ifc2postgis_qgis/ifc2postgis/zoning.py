# -*- coding: utf-8 -*-
"""Zoning and room analysis tools for ifc2postgis-QGIS."""

import io
import re
import zipfile
from collections import Counter
from types import SimpleNamespace

_STEP_STRING_ARG = re.compile(r"'((?:[^']|'')*)'|([^,()]+)")
_IFCSPACE_ENTITY = re.compile(
    r"=\s*IFCSPACE\s*\((.*?)\)\s*;", re.IGNORECASE | re.DOTALL
)


def _read_ifc_text(ifc_file):
    if zipfile.is_zipfile(ifc_file):
        with zipfile.ZipFile(ifc_file) as archive:
            ifc_names = [
                name
                for name in archive.namelist()
                if name.lower().endswith(u".ifc")
            ]
            if not ifc_names:
                return u""
            return archive.read(ifc_names[0]).decode("utf-8", errors="replace")
    with io.open(ifc_file, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def _split_step_args(argument_text):
    args = []
    for quoted, raw in _STEP_STRING_ARG.findall(argument_text):
        if quoted is not None:
            args.append(quoted.replace("''", "'").strip() or None)
        else:
            token = raw.strip()
            args.append(token if token and token != u"$" else None)
    return args


def _fallback_ifcspaces(ifc_file):
    content = _read_ifc_text(ifc_file)
    spaces = []
    for match in _IFCSPACE_ENTITY.finditer(content):
        args = _split_step_args(match.group(1))
        spaces.append(
            SimpleNamespace(
                GlobalId=args[0] if len(args) > 0 else None,
                Name=args[2] if len(args) > 2 else None,
                ObjectType=args[4] if len(args) > 4 else None,
                LongName=args[7] if len(args) > 7 else None,
                RoomType=None,
            )
        )
    return spaces


def _is_missing_dependency(exc):
    current = exc
    seen = set()
    while current is not None and id(current) not in seen:
        if isinstance(current, ImportError):
            return True
        seen.add(id(current))
        current = (
            getattr(current, "__cause__", None)
            or getattr(current, "__context__", None)
        )
    return False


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
    try:
        import ifcopenshell

        ifc = ifcopenshell.open(ifc_file)
    except ImportError:
        spaces_data = _fallback_ifcspaces(ifc_file)
    except Exception as exc:
        if _is_missing_dependency(exc):
            spaces_data = _fallback_ifcspaces(ifc_file)
        else:
            raise RuntimeError(
                u"Cannot open IFC file: {0}".format(str(exc))
            ) from exc
    else:
        spaces_data = ifc.by_type("IfcSpace")

    space_types = _SPACE_TYPES
    spaces = []
    labels = []
    room_types = []
    mappings = {}

    for space in spaces_data:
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
