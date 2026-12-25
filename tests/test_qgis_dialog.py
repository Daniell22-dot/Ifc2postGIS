"""Focused unit tests for the QGIS plugin dialog using lightweight stubs."""

import importlib.util
import pathlib
import sys
import types
from unittest.mock import patch

import ifcopenshell

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "ifc2postgis_qgis" / "ifc2postgis"


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in self.slots:
            slot(*args)


class _Crs:
    def __init__(self, srid=4326):
        if isinstance(srid, str) and srid.upper().startswith("EPSG:"):
            srid = int(srid.split(":", 1)[1])
        self.srid = srid

    def postgisSrid(self):
        return self.srid

    def isValid(self):
        return self.srid > 0

    def __eq__(self, other):
        return isinstance(other, _Crs) and other.srid == self.srid


class _Point:
    def __init__(self, x, y):
        self.x_value = x
        self.y_value = y

    def x(self):
        return self.x_value

    def y(self):
        return self.y_value


class _Widget:
    def __init__(self, *args, **kwargs):
        self.enabled = True
        self.checked = False
        self.text_value = ""
        self.current_text = ""
        self.visible = True
        self.value_value = 0.0
        self.items = []
        self.toggled = _Signal()
        self.clicked = _Signal()
        self.valueChanged = _Signal()

    def setEnabled(self, value):
        self.enabled = bool(value)

    def isEnabled(self):
        return self.enabled

    def setDisabled(self, value):
        self.enabled = not bool(value)

    def setChecked(self, value):
        if self.checked != bool(value):
            self.checked = bool(value)
            self.toggled.emit(self.checked)

    def isChecked(self):
        return self.checked

    def setText(self, value):
        self.text_value = value

    def text(self):
        return self.text_value

    def setPlainText(self, value):
        self.text_value = value

    def setPlaceholderText(self, value):
        self.placeholder = value

    def setAlignment(self, value):
        self.alignment = value

    def setMaximumHeight(self, value):
        self.max_height = value

    def setReadOnly(self, value):
        self.read_only = value

    def setVisible(self, value):
        self.visible = bool(value)

    def setValue(self, value):
        self.value_value = value
        self.valueChanged.emit(value)

    def value(self):
        return self.value_value

    def setRange(self, minimum, maximum):
        self.minimum = minimum
        self.maximum = maximum

    def setDecimals(self, decimals):
        self.decimals = decimals

    def addItems(self, items):
        self.items.extend(items)

    def addItem(self, item, data=None):
        self.items.append((item, data))

    def setCurrentText(self, text):
        self.current_text = text

    def currentText(self):
        return self.current_text

    def currentData(self):
        for item, data in self.items:
            if item == self.current_text:
                return data
        return None

    def setCrs(self, crs):
        self.current_crs = crs

    def crs(self):
        return getattr(self, "current_crs", _Crs(4326))

    def addWidget(self, widget):
        pass

    def addLayout(self, layout):
        pass

    def setLayout(self, layout):
        pass

    def setDefault(self, value):
        self.default = value

    def setWindowTitle(self, title):
        self.window_title = title

    def resize(self, width, height):
        self.size = (width, height)

    def exec_(self):
        return 1


class _TableItem:
    def __init__(self, text=""):
        self.text_value = text
        self.flags_value = 0

    def setText(self, value):
        self.text_value = value

    def text(self):
        return self.text_value

    def setFlags(self, flags):
        self.flags_value = flags

    def flags(self):
        return self.flags_value


class _TableWidget(_Widget):
    def __init__(self, rows=0, columns=0, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.row_count = rows
        self.column_count = columns
        self.rows = {}
        self.headers = []
        self.column_widths = {}

    def setHorizontalHeaderLabels(self, labels):
        self.headers = list(labels)

    def setColumnWidth(self, column, width):
        self.column_widths[column] = width

    def setRowCount(self, count):
        self.row_count = count
        if count == 0:
            self.rows.clear()
        else:
            self.rows = {
                key: value for key, value in self.rows.items()
                if key[0] < count
            }

    def rowCount(self):
        return self.row_count

    def columnCount(self):
        return self.column_count

    def setItem(self, row, column, item):
        self.rows[(row, column)] = item

    def item(self, row, column):
        return self.rows.get((row, column))

    def setCellWidget(self, row, column, widget):
        self.rows[(row, column)] = widget

    def cellWidget(self, row, column):
        return self.rows.get((row, column))


def _qgis_stubs():
    class _Thread:
        def __init__(self, parent=None):
            self.running = False
            self.finished = _Signal()

        def isRunning(self):
            return self.running

        def start(self):
            self.running = True
            try:
                self.run()
            finally:
                self.running = False

        def deleteLater(self):
            pass

    class _CoordinateTransform:
        calls = []

        def __init__(self, source, destination, project):
            self.source = source
            self.destination = destination
            _CoordinateTransform.calls.append((source.srid, destination.srid))

        def transform(self, point):
            return _Point(point.x() + 1000.0, point.y() + 2000.0)

    class _Project:
        @classmethod
        def instance(cls):
            if not hasattr(cls, "_instance"):
                cls._instance = cls()
            return cls._instance

        def addMapLayer(self, layer):
            pass

        def removeMapLayer(self, layer_id):
            pass

    class _MapTool:
        def __init__(self, canvas):
            self.canvas = canvas

    class _Application:
        @staticmethod
        def processEvents():
            pass

        @staticmethod
        def qgisSettingsDirPath():
            return str(ROOT / ".pytest_cache")

    class _MessageBox:
        calls = []

        @classmethod
        def critical(cls, *args):
            cls.calls.append(("critical", args))

        @classmethod
        def information(cls, *args):
            cls.calls.append(("information", args))

        @classmethod
        def warning(cls, *args):
            cls.calls.append(("warning", args))

        @classmethod
        def question(cls, *args):
            return cls.Yes

        Yes = 16384
        No = 65536

    class _FileDialog(_Widget):
        selected_path = ""

        @classmethod
        def getOpenFileName(cls, *args, **kwargs):
            return cls.selected_path, ""

    qgis = types.ModuleType("qgis")
    core = types.ModuleType("qgis.core")
    gui = types.ModuleType("qgis.gui")
    pyqt = types.ModuleType("qgis.PyQt")
    qtcore = types.ModuleType("qgis.PyQt.QtCore")
    qtwidgets = types.ModuleType("qgis.PyQt.QtWidgets")

    core.QgsApplication = _Application
    core.QgsCoordinateReferenceSystem = _Crs
    core.QgsCoordinateTransform = _CoordinateTransform
    core.QgsDataSourceUri = _Widget
    core.QgsFeature = _Widget
    core.QgsGeometry = _Widget
    core.QgsProject = _Project
    core.QgsVectorLayer = _Widget
    gui.QgsMapToolEmitPoint = _MapTool
    gui.QgsProjectionSelectionWidget = _Widget
    qtcore.Qt = types.SimpleNamespace(
        AlignTop=1, ItemIsEnabled=2, ItemIsSelectable=4, ItemIsEditable=8
    )
    qtcore.QThread = _Thread
    qtcore.pyqtSignal = lambda *args: _Signal()
    for name in (
        "QCheckBox", "QComboBox", "QDialog", "QDialogButtonBox",
        "QDoubleSpinBox", "QGroupBox", "QHBoxLayout",
        "QLabel", "QLineEdit", "QMessageBox", "QPushButton", "QTextEdit",
        "QVBoxLayout",
    ):
        setattr(qtwidgets, name, _MessageBox if name == "QMessageBox" else _Widget)
    qtwidgets.QFileDialog = _FileDialog
    qtwidgets.QTableWidget = _TableWidget
    qtwidgets.QTableWidgetItem = _TableItem

    qgis.core = core
    qgis.gui = gui
    qgis.PyQt = pyqt
    pyqt.QtCore = qtcore
    pyqt.QtWidgets = qtwidgets

    return {
        "qgis": qgis,
        "qgis.core": core,
        "qgis.gui": gui,
        "qgis.PyQt": pyqt,
        "qgis.PyQt.QtCore": qtcore,
        "qgis.PyQt.QtWidgets": qtwidgets,
    }


def _load_dialog():
    spec = importlib.util.spec_from_file_location(
        "ifc2postgis_dialog_test",
        PLUGIN_DIR / "dialog.py",
        submodule_search_locations=[str(PLUGIN_DIR)],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def _make_dialog(dialog_mod):
    iface = types.SimpleNamespace(
        mapCanvas=lambda: None,
        messageBar=lambda: types.SimpleNamespace(
            pushWarning=lambda *a: None, pushCritical=lambda *a: None
        ),
    )
    return dialog_mod.Ifc2postgisDialog(iface)


def test_setup_ui_space_classification_defaults():
    stubs = _qgis_stubs()
    with patch.dict(sys.modules, stubs):
        dialog_mod = _load_dialog()
        dialog = _make_dialog(dialog_mod)
        assert dialog.auto_detect_checkbox.isChecked()
        assert dialog.default_room_type_combo.currentText() == "Other"
        assert not dialog.scan_button.isEnabled()
        assert dialog.space_table.columnCount() == 2
        assert dialog.space_table.headers == [
            "IFC Space Name", "Mapped Room Type"
        ]
        assert dialog.import_tag_input.text() == ""
        assert dialog.crs_info_label.text() == "Current CRS: EPSG:4326"

        dialog.local_crs_checkbox.setChecked(True)
        assert not dialog.crs_widget.isEnabled()
        assert dialog.crs_info_label.text() == "Current CRS: Local (SRID 0)"


def test_scan_spaces_populates_table_and_passes_overrides():
    stubs = _qgis_stubs()
    with patch.dict(sys.modules, stubs):
        dialog_mod = _load_dialog()
        dialog = _make_dialog(dialog_mod)
        dialog.ifc_file_input.setText("model.ifc")
        dialog.db_url_input.setText("postgresql://user:pass@localhost:5432/db")
        dialog.import_tag_input.setText("BLDG-42")
        dialog.default_room_type_combo.setCurrentText("Unclassified")

        mappings = [
            {"label": "WC - Male", "room_type": "Restroom"},
            {"label": "Room 101", "room_type": "Other"},
        ]
        with patch.object(
            dialog_mod, "analyze_spaces", return_value={"space_mappings": mappings}
        ) as analyze:
            dialog.scan_spaces(notify_on_error=True)
        assert analyze.call_args.kwargs["default_room_type"] == "Unclassified"
        assert dialog.scan_button.isEnabled()
        assert dialog.space_table.rowCount() == 2
        assert dialog.space_table.item(0, 0).text() == "WC - Male"
        assert dialog.space_table.cellWidget(0, 1).currentText() == "Restroom"
        assert dialog.space_table.item(1, 0).text() == "Room 101"

        dialog.space_table.cellWidget(1, 1).setCurrentText("Office")

        calls = []

        def failing_process_ifc(**kwargs):
            calls.append(kwargs)
            raise ValueError("boom")

        with patch.object(dialog, "_load_process_ifc", return_value=failing_process_ifc):
            dialog.run_conversion()

        assert len(calls) == 1
        assert calls[0]["room_type"] is None
        assert calls[0]["is_corridor"] is False
        assert calls[0]["auto_detect"] is True
        assert calls[0]["default_room_type"] == "Unclassified"
        assert calls[0]["room_overrides"] == {
            "WC - Male": "Restroom",
            "Room 101": "Office",
        }
        assert calls[0]["asset_tag"] == "BLDG-42"
        assert calls[0]["transform_json"]["classification_mode"] == "auto"
        assert calls[0]["transform_json"]["import_tag"] == "BLDG-42"
        assert calls[0]["transform_json"]["user_transform"] is None


def test_auto_detect_disabled_uses_uniform_room_type():
    stubs = _qgis_stubs()
    with patch.dict(sys.modules, stubs):
        dialog_mod = _load_dialog()
        dialog = _make_dialog(dialog_mod)
        dialog.auto_detect_checkbox.setChecked(False)
        assert not dialog.scan_button.isEnabled()
        assert not dialog.space_table.isEnabled()
        assert dialog.default_room_type_label.text() == "Room type for all spaces:"

        dialog.ifc_file_input.setText("model.ifc")
        dialog.db_url_input.setText("postgresql://user:pass@localhost:5432/db")
        dialog.default_room_type_combo.setCurrentText("Lobby")
        calls = []
        with patch.object(
            dialog, "_load_process_ifc",
            return_value=lambda **kwargs: calls.append(kwargs),
        ):
            dialog.run_conversion()

        assert calls[0]["auto_detect"] is False
        assert calls[0]["room_overrides"] == {}
        assert calls[0]["default_room_type"] == "Lobby"


def test_select_ifc_file_scans_spaces():
    stubs = _qgis_stubs()
    with patch.dict(sys.modules, stubs):
        dialog_mod = _load_dialog()
        dialog = _make_dialog(dialog_mod)
        stubs["qgis.PyQt.QtWidgets"].QFileDialog.selected_path = "chosen.ifc"
        with patch.object(
            dialog_mod, "analyze_spaces",
            return_value={"space_mappings": [
                {"label": "Main Corridor", "room_type": "Corridor"}
            ]},
        ) as analyze:
            dialog.select_ifc_file()

        assert analyze.call_args.args[0] == "chosen.ifc"
        assert dialog.scan_button.isEnabled()
        assert dialog.space_table.rowCount() == 1
        assert dialog.space_table.cellWidget(0, 1).currentText() == "Corridor"


def test_geo_map_point_transforms_canvas_crs_to_preview_crs():
    stubs = _qgis_stubs()
    canvas = types.SimpleNamespace(
        mapSettings=lambda: types.SimpleNamespace(destinationCrs=lambda: _Crs(4326))
    )
    with patch.dict(sys.modules, stubs):
        dialog_mod = _load_dialog()
        dialog = dialog_mod.Ifc2postgisDialog.__new__(dialog_mod.Ifc2postgisDialog)
        dialog.iface = types.SimpleNamespace(mapCanvas=lambda: canvas)
        dialog.crs_widget = _Widget()
        dialog.crs_widget.setCrs(_Crs(3857))
        dialog.geo_preview_points_layer = types.SimpleNamespace(
            isValid=lambda: True, crs=lambda: _Crs(3857)
        )
        dialog.geo_preview_mesh_layer = None

        point = dialog._geo_map_point(_Point(10.0, 20.0))
        assert (point.x(), point.y()) == (1010.0, 2020.0)
        assert stubs["qgis.core"].QgsCoordinateTransform.calls[-1] == (4326, 3857)


def test_geo_rotate_tool_uses_map_point_and_wraps_angle():
    stubs = _qgis_stubs()
    with patch.dict(sys.modules, stubs):
        dialog_mod = _load_dialog()
        dialog = dialog_mod.Ifc2postgisDialog.__new__(dialog_mod.Ifc2postgisDialog)
        dialog.geo_transform = dialog_mod.RigidTransform()
        dialog.geo_pivot = (0.0, 0.0, 0.0)
        dialog._geo_values_changed_from_tool = lambda: None
        dialog._restore_map_tool = lambda: None
        dialog._geo_map_point = lambda point: point

        tool = dialog_mod._GeoRotateTool(dialog, _Widget())
        tool.canvasPressEvent(types.SimpleNamespace(mapPoint=lambda: _Point(1.0, 0.0)))
        tool.canvasMoveEvent(types.SimpleNamespace(mapPoint=lambda: _Point(0.0, -1.0)))
        assert dialog.geo_transform.rotation == -90.0
        tool.canvasReleaseEvent(None)


def _load_zoning():
    spec = importlib.util.spec_from_file_location(
        "ifc2postgis_zoning_test", PLUGIN_DIR / "zoning.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_analyze_spaces_raises_on_missing_file():
    stubs = _qgis_stubs()
    with patch.dict(sys.modules, stubs):
        module = _load_zoning()
        try:
            module.analyze_spaces(str(ROOT / "does_not_exist.ifc"))
        except RuntimeError as exc:
            assert "Cannot open IFC file" in str(exc)
        else:
            raise AssertionError("Expected RuntimeError")
        assert stubs["qgis.PyQt.QtWidgets"].QMessageBox.calls == []


def test_analyze_spaces_infers_room_types_and_unique_mappings(tmp_path):
    model = ifcopenshell.file(schema="IFC4")
    model.create_entity("IfcSpace", GlobalId="SPACE1", Name="WC - Male")
    model.create_entity("IfcSpace", GlobalId="SPACE2", Name="WC - Male")
    model.create_entity("IfcSpace", GlobalId="SPACE3", Name="Main Corridor")
    model.create_entity("IfcSpace", GlobalId="SPACE4", Name="Room 101")
    path = tmp_path / "model.ifc"
    model.write(str(path))

    results = _load_zoning().analyze_spaces(
        str(path), default_room_type="Unclassified"
    )
    assert results["room_stats"]["total_spaces"] == 4
    assert results["room_stats"]["by_type"] == {
        "Restroom": 2,
        "Corridor": 1,
        "Unclassified": 1,
    }
    assert results["room_stats"]["by_name"]["WC - Male"] == 2
    assert results["space_mappings"] == [
        {"label": "Main Corridor", "room_type": "Corridor"},
        {"label": "Room 101", "room_type": "Unclassified"},
        {"label": "WC - Male", "room_type": "Restroom"},
    ]


def test_run_conversion_runs_worker_and_reports_failure():
    stubs = _qgis_stubs()
    with patch.dict(sys.modules, stubs):
        dialog_mod = _load_dialog()
        iface = types.SimpleNamespace(
            mapCanvas=lambda: None,
            messageBar=lambda: types.SimpleNamespace(
                pushWarning=lambda *a: None, pushCritical=lambda *a: None
            ),
        )
        dialog = dialog_mod.Ifc2postgisDialog(iface)
        dialog.ifc_file_input.setText("model.ifc")
        dialog.db_url_input.setText("postgresql://user:pass@localhost:5432/db")

        calls = []

        def failing_process_ifc(**kwargs):
            calls.append(kwargs)
            raise ValueError("boom")

        with patch.object(dialog, "_load_process_ifc", return_value=failing_process_ifc):
            dialog.run_conversion()

        assert len(calls) == 1
        assert calls[0]["file_path"] == "model.ifc"
        assert calls[0]["geo_transform"] is None
        assert calls[0]["transform_json"]["mode"] == "direct"
        assert calls[0]["transform_json"]["target_srid"] == 4326
        assert "boom" in dialog.status_label.text()
        assert dialog.run_button.isEnabled()

        transform = dialog_mod.RigidTransform(dx=100, dy=50, rotation=90)
        with patch.object(dialog, "_load_process_ifc", return_value=failing_process_ifc):
            dialog.run_conversion(geo_transform=transform)

        assert calls[1]["transform_json"]["mode"] == "user_georeference"
        assert calls[1]["transform_json"]["user_transform"]["dx"] == 100.0
        assert calls[1]["transform_json"]["user_transform"]["rotation"] == 90.0
