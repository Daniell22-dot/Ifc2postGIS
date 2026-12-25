import importlib.util
import inspect
import pathlib
import shutil
import sys
import tempfile
import types
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN_SOURCE = ROOT / "ifc2postgis_qgis" / "ifc2postgis"
MODULE_NAME = "ifc2postgis_packaged_test"


def _qgis_stubs():
    qgis = types.ModuleType("qgis")
    pyqt = types.ModuleType("qgis.PyQt")
    qtgui = types.ModuleType("qgis.PyQt.QtGui")
    qtwidgets = types.ModuleType("qgis.PyQt.QtWidgets")

    qtgui.QIcon = type("QIcon", (), {"__init__": lambda self, *a, **k: None})
    qtwidgets.QAction = type(
        "QAction", (), {"__init__": lambda self, *a, **k: None}
    )

    pyqt.QtGui = qtgui
    pyqt.QtWidgets = qtwidgets
    qgis.PyQt = pyqt

    return {
        "qgis": qgis,
        "qgis.PyQt": pyqt,
        "qgis.PyQt.QtGui": qtgui,
        "qgis.PyQt.QtWidgets": qtwidgets,
    }


def test_class_factory_uses_relative_plugin_import():
    """The plugin must load independently of its installed folder name."""
    with tempfile.TemporaryDirectory() as tmp:
        destination = pathlib.Path(tmp) / "installed_under_any_name"
        shutil.copytree(
            PLUGIN_SOURCE,
            destination,
            ignore=lambda _dir, names: [
                name for name in names if name == "__pycache__"
            ],
        )

        spec = importlib.util.spec_from_file_location(
            MODULE_NAME,
            destination / "__init__.py",
            submodule_search_locations=[str(destination)],
        )
        module = importlib.util.module_from_spec(spec)

        with patch.dict(sys.modules, _qgis_stubs()):
            sys.modules[MODULE_NAME] = module
            try:
                spec.loader.exec_module(module)
                plugin = module.classFactory(object())
            finally:
                for name in list(sys.modules):
                    if name == MODULE_NAME or name.startswith(MODULE_NAME + "."):
                        del sys.modules[name]

    assert plugin.__class__.__name__ == "Ifc2postgisQgisPlugin"


def test_plugin_core_matches_dialog_usage():
    """Bundled core must expose RigidTransform and the dialog's process_ifc options."""
    sys.path.insert(0, str(ROOT))
    try:
        from ifc2postgis_qgis.ifc2postgis.core.parser import process_ifc
        from ifc2postgis_qgis.ifc2postgis.core.transform import RigidTransform
    finally:
        sys.path.remove(str(ROOT))

    assert RigidTransform(dx=10).apply(0, 0) == (10.0, 0.0, 0.0)
    params = inspect.signature(process_ifc).parameters
    for name in (
        "file_path",
        "db_url",
        "srid",
        "schema",
        "drop_tables",
        "source_srid",
        "room_type",
        "asset_tag",
        "is_corridor",
        "geo_transform",
        "room_overrides",
        "default_room_type",
        "auto_detect",
        "transform_json",
    ):
        assert name in params
