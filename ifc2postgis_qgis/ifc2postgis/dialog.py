# -*- coding: utf-8 -*-
"""Dialog for ifc2postgis-QGIS plugin."""

import math
from urllib.parse import parse_qsl, unquote, urlparse
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDataSourceUri,
    QgsFeature,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
)
from qgis.gui import QgsMapToolEmitPoint, QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import Qt, QThread, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
)
from .core.space_types import DEFAULT_ROOM_TYPE, ROOM_TYPE_CHOICES
from .core.transform import RigidTransform
from .deps import ensure_dependencies
from .zoning import analyze_spaces


class _ConversionWorker(QThread):
    """Run the IFC conversion off the GUI thread."""

    succeeded = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, process_ifc, kwargs, parent=None):
        super().__init__(parent)
        self.process_ifc = process_ifc
        self.kwargs = kwargs

    def run(self):
        try:
            self.process_ifc(**self.kwargs)
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit()


class _GeoMoveTool(QgsMapToolEmitPoint):
    def __init__(self, dialog, canvas):
        super().__init__(canvas)
        self.dialog = dialog
        self.last_point = None

    def canvasPressEvent(self, event):
        self.last_point = self.dialog._geo_map_point(event.mapPoint())

    def canvasMoveEvent(self, event):
        if self.last_point is None:
            return
        point = self.dialog._geo_map_point(event.mapPoint())
        self.dialog.geo_transform.dx += point.x() - self.last_point.x()
        self.dialog.geo_transform.dy += point.y() - self.last_point.y()
        self.last_point = point
        self.dialog._geo_values_changed_from_tool()

    def canvasReleaseEvent(self, event):
        self.last_point = None
        self.dialog._restore_map_tool()


class _GeoRotateTool(QgsMapToolEmitPoint):
    def __init__(self, dialog, canvas):
        super().__init__(canvas)
        self.dialog = dialog
        self.pivot = None
        self.start_angle = 0.0
        self.start_rotation = 0.0

    def canvasPressEvent(self, event):
        self.pivot = self.dialog._geo_pivot_target()
        point = self.dialog._geo_map_point(event.mapPoint())
        self.start_angle = math.atan2(
            point.y() - self.pivot[1], point.x() - self.pivot[0]
        )
        self.start_rotation = self.dialog.geo_transform.rotation

    def canvasMoveEvent(self, event):
        if self.pivot is None:
            return
        point = self.dialog._geo_map_point(event.mapPoint())
        angle = math.atan2(point.y() - self.pivot[1], point.x() - self.pivot[0])
        delta = math.degrees(angle - self.start_angle)
        if delta > 180.0:
            delta -= 360.0
        elif delta < -180.0:
            delta += 360.0
        self.dialog.geo_transform.rotation = self.start_rotation + delta
        self.dialog._geo_values_changed_from_tool()

    def canvasReleaseEvent(self, event):
        self.pivot = None
        self.dialog._restore_map_tool()


class Ifc2postgisDialog(QDialog):
    """Dialog for configuring and running IFC to PostGIS conversion."""

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle(u"IFC to PostGIS Conversion")
        self.resize(560, 760)
        self.loaded_layers = []
        self.pointcloud_layer = None
        self.mesh_layer = None
        self.geo_transform = RigidTransform()
        self.geo_source_wkts = []
        self.geo_source_mesh_wkts = []
        self.geo_preview_points_layer = None
        self.geo_preview_mesh_layer = None
        self.geo_pivot = (0.0, 0.0, 0.0)
        self.geo_map_tool = None
        self.previous_map_tool = None
        self.syncing_geo_fields = False
        self.conversion_worker = None
        self.setupUi()
        self.bookmarks = self.load_bookmarks()

    def setupUi(self):
        layout = QVBoxLayout(self)

        self.ifc_file_label = QLabel(u"IFC File:")
        self.ifc_file_input = QLineEdit()
        self.ifc_file_button = QPushButton(u"Browse...")
        self.ifc_file_button.clicked.connect(self.select_ifc_file)
        self.scan_button = QPushButton(u"Scan Rooms")
        self.scan_button.clicked.connect(self.scan_spaces)
        self.scan_button.setEnabled(False)

        file_layout = QHBoxLayout()
        file_layout.addWidget(self.ifc_file_label)
        file_layout.addWidget(self.ifc_file_input)
        file_layout.addWidget(self.ifc_file_button)
        file_layout.addWidget(self.scan_button)
        layout.addLayout(file_layout)

        self.db_url_label = QLabel(u"PostgreSQL Connection URL:")
        self.db_url_input = QLineEdit()
        self.db_url_input.setPlaceholderText(
            u"PostgreSQL connection URL\n"
            u"postgresql://USER:PASSWORD@HOST:5432/DBNAME?sslmode=require"
        )

        layout.addWidget(self.db_url_label)
        layout.addWidget(self.db_url_input)

        self.schema_label = QLabel(u"Schema:")
        self.schema_input = QLineEdit(u"public")

        schema_layout = QHBoxLayout()
        schema_layout.addWidget(self.schema_label)
        schema_layout.addWidget(self.schema_input)
        layout.addLayout(schema_layout)

        self.import_tag_label = QLabel(u"Building / Import Tag (optional):")
        self.import_tag_input = QLineEdit()
        self.import_tag_input.setPlaceholderText(
            u"Fallback tag for spaces without an IFC AssetTag"
        )
        import_tag_layout = QHBoxLayout()
        import_tag_layout.addWidget(self.import_tag_label)
        import_tag_layout.addWidget(self.import_tag_input)
        layout.addLayout(import_tag_layout)

        self.crs_label = QLabel(u"Coordinate Reference System (CRS):")
        self.crs_widget = QgsProjectionSelectionWidget()
        self.crs_widget.setCrs(QgsCoordinateReferenceSystem(u"EPSG:4326"))

        crs_layout = QHBoxLayout()
        crs_layout.addWidget(self.crs_label)
        crs_layout.addWidget(self.crs_widget)
        layout.addLayout(crs_layout)

        self.local_crs_checkbox = QCheckBox(u"Use local coordinates (SRID 0)")
        self.local_crs_checkbox.setChecked(False)
        self.local_crs_checkbox.toggled.connect(self.update_crs_widget)
        layout.addWidget(self.local_crs_checkbox)

        self.space_group_box = QGroupBox(u"Space Classification")
        space_layout = QVBoxLayout()

        self.auto_detect_checkbox = QCheckBox(
            u"Auto-detect room types from IFC (Name / LongName / ObjectType)"
        )
        self.auto_detect_checkbox.setChecked(True)
        self.auto_detect_checkbox.toggled.connect(
            self.update_space_classification_state
        )
        space_layout.addWidget(self.auto_detect_checkbox)

        default_layout = QHBoxLayout()
        self.default_room_type_label = QLabel(u"Default room type if unknown:")
        self.default_room_type_combo = QComboBox()
        self.default_room_type_combo.addItems(list(ROOM_TYPE_CHOICES))
        self.default_room_type_combo.setCurrentText(DEFAULT_ROOM_TYPE)
        default_layout.addWidget(self.default_room_type_label)
        default_layout.addWidget(self.default_room_type_combo)
        space_layout.addLayout(default_layout)

        self.space_map_label = QLabel(
            u"Scan an IFC file to review space classifications."
        )
        space_layout.addWidget(self.space_map_label)

        self.space_table = QTableWidget(0, 2)
        self.space_table.setHorizontalHeaderLabels(
            [u"IFC Space Name", u"Mapped Room Type"]
        )
        self.space_table.setColumnWidth(0, 320)
        self.space_table.setColumnWidth(1, 180)
        space_layout.addWidget(self.space_table)

        self.space_group_box.setLayout(space_layout)
        layout.addWidget(self.space_group_box)

        self.drop_checkbox = QCheckBox(u"Drop existing tables")
        self.drop_checkbox.setChecked(False)
        layout.addWidget(self.drop_checkbox)

        self.zoning_checkbox = QCheckBox(u"Run room analysis on spaces")
        self.zoning_checkbox.setChecked(True)
        layout.addWidget(self.zoning_checkbox)

        self.screenshot_button = QPushButton(u"Take Screenshot")
        self.screenshot_button.clicked.connect(self.take_screenshot)
        self.screenshot_button.setEnabled(False)
        layout.addWidget(self.screenshot_button)

        self.reparse_button = QPushButton(u"Reparse IFC")
        self.reparse_button.clicked.connect(self.reparse_ifc)
        self.reparse_button.setEnabled(False)
        layout.addWidget(self.reparse_button)

        self.run_button = QPushButton(u"Convert IFC")
        self.run_button.clicked.connect(self.run_conversion)
        self.run_button.setDefault(True)
        layout.addWidget(self.run_button)

        self.crs_group_box = QGroupBox(u"Coordinate Reference System")
        crs_group_layout = QVBoxLayout()

        self.crs_info_label = QLabel(u"")
        self._update_crs_info_label()
        crs_group_layout.addWidget(self.crs_info_label)

        self.update_crs_button = QPushButton(u"Change CRS/SRID")
        self.update_crs_button.clicked.connect(self.update_crs)
        crs_group_layout.addWidget(self.update_crs_button)

        self.crs_group_box.setLayout(crs_group_layout)
        layout.addWidget(self.crs_group_box)

        self.georef_group_box = QGroupBox(u"Georeferencing")
        georef_layout = QVBoxLayout()

        self.georef_status_label = QLabel(
            u"Convert IFC first, then start georeferencing."
        )
        georef_layout.addWidget(self.georef_status_label)

        geo_button_layout = QHBoxLayout()
        self.geo_start_button = QPushButton(u"Start Preview")
        self.geo_start_button.clicked.connect(self.start_georeferencing)
        self.geo_move_button = QPushButton(u"Move (drag)")
        self.geo_move_button.clicked.connect(self.start_geo_move)
        self.geo_move_button.setEnabled(False)
        self.geo_rotate_button = QPushButton(u"Rotate (drag)")
        self.geo_rotate_button.clicked.connect(self.start_geo_rotate)
        self.geo_rotate_button.setEnabled(False)
        self.geo_reset_button = QPushButton(u"Reset")
        self.geo_reset_button.clicked.connect(self.reset_georeferencing)
        self.geo_reset_button.setEnabled(False)
        geo_button_layout.addWidget(self.geo_start_button)
        geo_button_layout.addWidget(self.geo_move_button)
        geo_button_layout.addWidget(self.geo_rotate_button)
        geo_button_layout.addWidget(self.geo_reset_button)
        georef_layout.addLayout(geo_button_layout)

        geo_fields_layout = QHBoxLayout()
        self.geo_x_spin = self._build_geo_spin(-1e12, 1e12, 0.0)
        self.geo_y_spin = self._build_geo_spin(-1e12, 1e12, 0.0)
        self.geo_z_spin = self._build_geo_spin(-1e12, 1e12, 0.0)
        self.geo_rotation_spin = self._build_geo_spin(-360.0, 360.0, 0.0)
        self.geo_scale_spin = self._build_geo_spin(0.000001, 1000.0, 1.0)
        for label, spin in (
            (u"dx", self.geo_x_spin),
            (u"dy", self.geo_y_spin),
            (u"dz", self.geo_z_spin),
            (u"rot", self.geo_rotation_spin),
            (u"scale", self.geo_scale_spin),
        ):
            field_layout = QHBoxLayout()
            field_layout.addWidget(QLabel(label))
            field_layout.addWidget(spin)
            geo_fields_layout.addLayout(field_layout)
        georef_layout.addLayout(geo_fields_layout)

        for spin in (
            self.geo_x_spin,
            self.geo_y_spin,
            self.geo_z_spin,
            self.geo_rotation_spin,
            self.geo_scale_spin,
        ):
            spin.valueChanged.connect(self._geo_spin_changed)

        self.geo_apply_button = QPushButton(u"Apply Georeferencing")
        self.geo_apply_button.clicked.connect(self.apply_georeferencing)
        self.geo_apply_button.setEnabled(False)
        georef_layout.addWidget(self.geo_apply_button)

        self.georef_group_box.setLayout(georef_layout)
        layout.addWidget(self.georef_group_box)

        self.status_label = QLabel(u"")
        self.status_label.setAlignment(Qt.AlignTop)
        layout.addWidget(self.status_label)

        # Log/output area - scrollable
        self.log_label = QLabel(u"Log/Output:")
        self.log_text = QTextEdit()
        self.log_text.setMaximumHeight(100)
        self.log_text.setReadOnly(True)
        self.log_text.setVisible(False)
        layout.addWidget(self.log_label)
        layout.addWidget(self.log_text)

        self.zoning_label = QLabel(u"Room Analysis:")
        self.zoning_text = QTextEdit()
        self.zoning_text.setMaximumHeight(150)
        self.zoning_text.setPlainText(u"")
        self.zoning_text.setVisible(False)
        layout.addWidget(self.zoning_label)
        layout.addWidget(self.zoning_text)

    def _build_geo_spin(self, minimum, maximum, value):
        spin = QDoubleSpinBox()
        spin.setDecimals(6)
        spin.setRange(float(minimum), float(maximum))
        spin.setValue(float(value))
        return spin

    def _sync_geo_fields(self):
        self.syncing_geo_fields = True
        transform = self.geo_transform
        try:
            self.geo_x_spin.setValue(transform.dx)
            self.geo_y_spin.setValue(transform.dy)
            self.geo_z_spin.setValue(transform.dz)
            self.geo_rotation_spin.setValue(transform.rotation)
            self.geo_scale_spin.setValue(transform.scale)
        finally:
            self.syncing_geo_fields = False
        if self.geo_source_wkts or self.geo_source_mesh_wkts:
            self.georef_status_label.setText(
                u"dx={0} dy={1} dz={2} rot={3} scale={4}".format(
                    transform.dx,
                    transform.dy,
                    transform.dz,
                    transform.rotation,
                    transform.scale,
                )
            )

    def _geo_spin_changed(self, _value=None):
        if self.syncing_geo_fields:
            return
        scale = self.geo_scale_spin.value()
        if scale <= 0:
            scale = 1.0
        self.geo_transform.dx = self.geo_x_spin.value()
        self.geo_transform.dy = self.geo_y_spin.value()
        self.geo_transform.dz = self.geo_z_spin.value()
        self.geo_transform.rotation = self.geo_rotation_spin.value()
        self.geo_transform.scale = scale
        self._sync_geo_fields()
        self._rebuild_geo_preview()

    def _geo_values_changed_from_tool(self):
        self._sync_geo_fields()
        self._rebuild_geo_preview()

    def _set_geo_buttons_enabled(self, enabled):
        self.geo_move_button.setEnabled(enabled)
        self.geo_rotate_button.setEnabled(enabled)
        self.geo_reset_button.setEnabled(enabled)
        self.geo_apply_button.setEnabled(enabled)

    def _geo_pivot_target(self):
        return (
            self.geo_pivot[0] + self.geo_transform.dx,
            self.geo_pivot[1] + self.geo_transform.dy,
            self.geo_pivot[2] + self.geo_transform.dz,
        )

    def _geo_map_point(self, point):
        """Convert a map-canvas point into the georeferencing preview CRS."""
        canvas = self.iface.mapCanvas()
        layer = self.geo_preview_points_layer or self.geo_preview_mesh_layer
        target_crs = (
            layer.crs()
            if layer is not None and layer.isValid()
            else QgsCoordinateReferenceSystem(
                u"EPSG:{0}".format(self.crs_widget.crs().postgisSrid())
            )
        )
        canvas_crs = (
            canvas.mapSettings().destinationCrs() if canvas is not None else None
        )
        if (
            canvas_crs is not None
            and canvas_crs.isValid()
            and target_crs.isValid()
            and canvas_crs != target_crs
        ):
            try:
                coordinate_transform = QgsCoordinateTransform(
                    canvas_crs, target_crs, QgsProject.instance()
                )
                return coordinate_transform.transform(point)
            except Exception:
                return point
        return point

    def _restore_map_tool(self):
        canvas = self.iface.mapCanvas()
        if canvas is not None and self.previous_map_tool is not None:
            try:
                canvas.setMapTool(self.previous_map_tool)
            except Exception:
                pass
        self.previous_map_tool = None
        self.geo_map_tool = None

    def _activate_geo_tool(self, tool):
        canvas = self.iface.mapCanvas()
        if canvas is None:
            QMessageBox.warning(self, u"Georeferencing", u"No map canvas is available.")
            return
        self._restore_map_tool()
        self.previous_map_tool = canvas.mapTool()
        self.geo_map_tool = tool
        canvas.setMapTool(tool)

    def start_georeferencing(self):
        if self.local_crs_checkbox.isChecked():
            QMessageBox.warning(
                self,
                u"Georeferencing",
                u"Select an EPSG CRS before georeferencing.",
            )
            return

        srid = self.crs_widget.crs().postgisSrid()
        if not srid:
            QMessageBox.warning(
                self,
                u"Georeferencing",
                u"Select an EPSG-based CRS before georeferencing.",
            )
            return

        if self.geo_source_wkts or self.geo_source_mesh_wkts:
            points_wkts = self.geo_source_wkts
            mesh_wkts = self.geo_source_mesh_wkts
        else:
            points_layer = self.pointcloud_layer
            if points_layer is None or not points_layer.isValid():
                points_layer = next(
                    (
                        item
                        for item in self.loaded_layers
                        if item.name() == u"IFC Point Cloud"
                    ),
                    None,
                )
            mesh_layer = self.mesh_layer
            if mesh_layer is None or not mesh_layer.isValid():
                mesh_layer = next(
                    (
                        item
                        for item in self.loaded_layers
                        if item.name() == u"IFC 3D Model (Mesh)"
                    ),
                    None,
                )
            if (points_layer is None or not points_layer.isValid()) and (
                mesh_layer is None or not mesh_layer.isValid()
            ):
                QMessageBox.information(
                    self,
                    u"Georeferencing",
                    u"Convert the IFC file first, then start georeferencing.",
                )
                return

            points_wkts = self._collect_geo_layer_wkts(points_layer)
            mesh_wkts = self._collect_geo_layer_wkts(mesh_layer)
            if not points_wkts and not mesh_wkts:
                QMessageBox.warning(
                    self,
                    u"Georeferencing",
                    u"The point cloud and 3D model layers have no geometry to preview.",
                )
                return

            self.geo_source_wkts = points_wkts
            self.geo_source_mesh_wkts = mesh_wkts

        self.geo_transform = RigidTransform()
        self._clear_geo_preview_layers()

        preview_points = self._create_geo_preview_layer(
            u"MultiPointZ", u"IFC Georeference Point Cloud", srid
        )
        preview_mesh = self._create_geo_preview_layer(
            u"MultiPolygonZ", u"IFC Georeference 3D Model", srid
        )
        if preview_points is None and preview_mesh is None:
            QMessageBox.warning(
                self,
                u"Georeferencing",
                u"QGIS could not create the georeferencing preview layers.",
            )
            return

        for layer in (preview_points, preview_mesh):
            if layer is not None:
                QgsProject.instance().addMapLayer(layer)
        self.geo_preview_points_layer = preview_points
        self.geo_preview_mesh_layer = preview_mesh
        self._rebuild_geo_preview()

        extent = None
        for layer in (preview_points, preview_mesh):
            if layer is None or layer.extent().isEmpty():
                continue
            if extent is None:
                extent = layer.extent()
            else:
                extent.combineExtentWith(layer.extent())
        if extent is not None:
            center = extent.center()
            self.geo_pivot = (center.x(), center.y(), 0.0)
        else:
            self.geo_pivot = (0.0, 0.0, 0.0)
        self.geo_transform.pivot = self.geo_pivot

        self._sync_geo_fields()
        self._set_geo_buttons_enabled(True)
        self.georef_status_label.setText(
            u"Preview ready: {0} point features, {1} mesh features. "
            u"Drag to move/rotate, or edit dx/dy/dz/rot/scale.".format(
                len(points_wkts), len(mesh_wkts)
            )
        )

    def _collect_geo_layer_wkts(self, layer):
        if layer is None or not layer.isValid():
            return []
        wkts = []
        for feature in layer.getFeatures():
            geometry = feature.geometry()
            if geometry is None or geometry.isEmpty():
                continue
            wkt = geometry.asWkt(6)
            if wkt:
                wkts.append(wkt)
        return wkts

    def _create_geo_preview_layer(self, geometry_type, title, srid):
        layer = QgsVectorLayer(
            u"{0}?crs=EPSG:{1}".format(geometry_type, srid), title, u"memory"
        )
        if not layer.isValid() and geometry_type.endswith(u"Z"):
            layer = QgsVectorLayer(
                u"{0}?crs=EPSG:{1}".format(geometry_type[:-1], srid),
                title,
                u"memory",
            )
        return layer if layer.isValid() else None

    def _clear_geo_preview_layers(self):
        for layer in (self.geo_preview_points_layer, self.geo_preview_mesh_layer):
            if layer is None:
                continue
            try:
                QgsProject.instance().removeMapLayer(layer.id())
            except Exception:
                pass
        self.geo_preview_points_layer = None
        self.geo_preview_mesh_layer = None

    def _fill_geo_preview_layer(self, layer, wkts):
        if layer is None or not layer.isValid():
            return

        provider = layer.dataProvider()
        feature_ids = layer.allFeatureIds()
        if feature_ids:
            provider.deleteFeatures(feature_ids)

        features = []
        for wkt in wkts:
            transformed_wkt = self.geo_transform.transform_wkt(wkt)
            geometry = QgsGeometry.fromWkt(transformed_wkt)
            if geometry is None or geometry.isNull():
                continue
            feature = QgsFeature()
            feature.setGeometry(geometry)
            features.append(feature)

        if features:
            provider.addFeatures(features)
        layer.updateExtents()
        layer.triggerRepaint()

    def _rebuild_geo_preview(self):
        self._fill_geo_preview_layer(
            self.geo_preview_points_layer, self.geo_source_wkts
        )
        self._fill_geo_preview_layer(
            self.geo_preview_mesh_layer, self.geo_source_mesh_wkts
        )

    def start_geo_move(self):
        if (
            self.geo_preview_points_layer is None
            and self.geo_preview_mesh_layer is None
        ):
            QMessageBox.information(
                self, u"Georeferencing", u"Start the preview before moving it."
            )
            return
        self._activate_geo_tool(_GeoMoveTool(self, self.iface.mapCanvas()))
        self.georef_status_label.setText(
            u"Drag on the map to move the IFC preview."
        )

    def start_geo_rotate(self):
        if (
            self.geo_preview_points_layer is None
            and self.geo_preview_mesh_layer is None
        ):
            QMessageBox.information(
                self, u"Georeferencing", u"Start the preview before rotating it."
            )
            return
        self._activate_geo_tool(_GeoRotateTool(self, self.iface.mapCanvas()))
        self.georef_status_label.setText(
            u"Drag around the preview centre to rotate it."
        )

    def reset_georeferencing(self):
        pivot = self.geo_pivot
        self.geo_transform = RigidTransform(pivot=pivot)
        self._sync_geo_fields()
        self._rebuild_geo_preview()

    def apply_georeferencing(self):
        if not self.geo_source_wkts and not self.geo_source_mesh_wkts:
            QMessageBox.information(
                self, u"Georeferencing", u"Start the preview before applying it."
            )
            return
        if self.local_crs_checkbox.isChecked():
            QMessageBox.warning(
                self,
                u"Georeferencing",
                u"Select an EPSG CRS before applying georeferencing.",
            )
            return

        answer = QMessageBox.question(
            self,
            u"Apply Georeferencing",
            u"Rebuild the IFC tables with the current move, rotation and scale?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return

        self._sync_geo_fields()
        self.run_conversion(geo_transform=self.geo_transform, force_drop=True)

    def update_crs_widget(self, checked):
        self.crs_widget.setEnabled(not checked)
        self._update_crs_info_label()
        if checked:
            self.clear_georeferencing()

    def _update_crs_info_label(self):
        if self.local_crs_checkbox.isChecked() or not self.crs_widget.isEnabled():
            label = u"Local (SRID 0)"
        else:
            label = u"EPSG:{0}".format(self.crs_widget.crs().postgisSrid())
        self.crs_info_label.setText(u"Current CRS: {0}".format(label))

    def update_space_classification_state(self, checked):
        self.scan_button.setEnabled(
            bool(checked) and bool(self.ifc_file_input.text().strip())
        )
        self.space_table.setEnabled(bool(checked))
        self.default_room_type_label.setText(
            u"Default room type if unknown:" if checked
            else u"Room type for all spaces:"
        )
        if checked:
            row_count = self.space_table.rowCount()
            self.space_map_label.setText(
                u"{0} unique IFC spaces ready to review.".format(row_count)
                if row_count
                else u"Scan an IFC file to review space classifications."
            )
        else:
            self.space_map_label.setText(
                u"Auto-detect disabled; all spaces use the selected room type."
            )

    def scan_spaces(self, notify_on_error=False):
        """Read unique IfcSpace labels and auto-map their room types."""
        ifc_file = self.ifc_file_input.text().strip()
        if not ifc_file:
            if notify_on_error:
                QMessageBox.warning(
                    self, u"Scan Rooms", u"Please select an IFC file first."
                )
            return

        self.scan_button.setEnabled(self.auto_detect_checkbox.isChecked())
        default_type = (
            self.default_room_type_combo.currentText().strip() or DEFAULT_ROOM_TYPE
        )
        deps_ok, deps_detail = ensure_dependencies(parent=self)
        if not deps_ok:
            self.space_map_label.setText(deps_detail)
            if notify_on_error:
                QMessageBox.warning(self, u"Scan Rooms", deps_detail)
        try:
            results = analyze_spaces(ifc_file, default_room_type=default_type)
        except Exception as exc:
            parts = [u"{0}: {1}".format(type(exc).__name__, str(exc))]
            cause = getattr(exc, "__cause__", None) or getattr(exc, "__context__", None)
            seen = set()
            while cause is not None and id(cause) not in seen:
                seen.add(id(cause))
                missing = getattr(cause, "name", None)
                parts.append(
                    u"{0}: {1}{2}".format(
                        type(cause).__name__,
                        str(cause),
                        u" [missing module: {0}]".format(missing)
                        if missing
                        else u"",
                    )
                )
                cause = (
                    getattr(cause, "__cause__", None)
                    or getattr(cause, "__context__", None)
                )
            message = u"Could not scan spaces: {0}".format(u" <- ".join(parts))
            self.space_map_label.setText(message)
            if notify_on_error:
                QMessageBox.warning(self, u"Scan Rooms", message)
            return

        self._populate_space_table(results.get("space_mappings", []))

    def _populate_space_table(self, mappings):
        self.space_table.setRowCount(0)
        self.space_table.setRowCount(len(mappings))
        for row, entry in enumerate(mappings):
            label = entry.get("label") or u"Unnamed"
            room_type = entry.get("room_type") or DEFAULT_ROOM_TYPE

            name_item = QTableWidgetItem(label)
            name_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.space_table.setItem(row, 0, name_item)

            combo = QComboBox()
            choices = list(ROOM_TYPE_CHOICES)
            if room_type not in choices:
                choices.append(room_type)
            combo.addItems(choices)
            combo.setCurrentText(room_type)
            self.space_table.setCellWidget(row, 1, combo)

        if mappings:
            self.space_map_label.setText(
                u"{0} unique IFC spaces found. Review or override their room "
                u"types before converting.".format(len(mappings))
            )
        else:
            self.space_map_label.setText(
                u"No IfcSpace elements found in the selected IFC file."
            )

    def _collect_room_overrides(self):
        if not self.auto_detect_checkbox.isChecked():
            return {}
        overrides = {}
        for row in range(self.space_table.rowCount()):
            item = self.space_table.item(row, 0)
            combo = self.space_table.cellWidget(row, 1)
            if item is None or combo is None:
                continue
            label = item.text().strip()
            room_type = combo.currentText().strip()
            if label and room_type:
                overrides[label] = room_type
        return overrides

    def _set_conversion_running(self, running):
        self.run_button.setEnabled(not running)
        self.reparse_button.setEnabled(not running)
        self.update_crs_button.setEnabled(not running)
        self.geo_apply_button.setEnabled(
            not running and bool(self.geo_source_wkts or self.geo_source_mesh_wkts)
        )
        if running:
            self.screenshot_button.setEnabled(False)

    def select_ifc_file(self):
        """Open file dialog to select IFC file."""
        file_path, _ = QFileDialog.getOpenFileName(
            self, u"Select IFC File", u"", u"IFC Files (*.ifc *.ifc.zip)")
        if file_path:
            self.ifc_file_input.setText(file_path)
            self.clear_georeferencing()
            self.scan_button.setEnabled(self.auto_detect_checkbox.isChecked())
            self.scan_spaces()

    def _load_process_ifc(self):
        """Return the converter bundled with the plugin.

        Always use the relative ``.core`` import so the plugin works no
        matter which folder QGIS installs it into.
        """
        from .core.parser import process_ifc

        return process_ifc

    def clear_georeferencing(self):
        self._restore_map_tool()
        self._clear_geo_preview_layers()
        self.geo_source_wkts = []
        self.geo_source_mesh_wkts = []
        self.geo_transform = RigidTransform()
        self._sync_geo_fields()
        self._set_geo_buttons_enabled(False)
        self.georef_status_label.setText(
            u"Convert IFC first, then start georeferencing."
        )

    def run_conversion(self, geo_transform=None, force_drop=False):
        """Run the IFC to PostGIS conversion."""
        ifc_file = self.ifc_file_input.text().strip()
        db_url = self.db_url_input.text().strip()
        schema = self.schema_input.text().strip() or u"public"

        if not ifc_file:
            QMessageBox.critical(self, u"Error", u"Please select an IFC file.")
            return

        if not db_url:
            QMessageBox.critical(self, u"Error", u"Please enter a PostgreSQL connection URL.")
            return

        if self.local_crs_checkbox.isChecked():
            srid = 0
            source_srid = 0
        else:
            srid = self.crs_widget.crs().postgisSrid()
            source_srid = 0 if geo_transform is not None else srid
            if not srid:
                QMessageBox.critical(
                    self,
                    u"Error",
                    u"Select an EPSG-based CRS or enable local coordinates.",
                )
                return

        auto_detect = self.auto_detect_checkbox.isChecked()
        default_room_type = (
            self.default_room_type_combo.currentText().strip() or DEFAULT_ROOM_TYPE
        )
        room_overrides = self._collect_room_overrides()
        asset_tag = self.import_tag_input.text().strip()

        deps_ok, deps_detail = ensure_dependencies(parent=self)
        if not deps_ok:
            QMessageBox.critical(
                self,
                u"Error",
                u"Cannot install the IFC converter dependencies: {0}".format(
                    deps_detail
                ),
            )
            return

        try:
            process_ifc = self._load_process_ifc()
        except ImportError as exc:
            QMessageBox.critical(
                self,
                u"Error",
                u"Cannot load the IFC converter: {0}: {1}\n\n"
                u"Use BIM Tools > Install/Repair Dependencies to retry.".format(
                    type(exc).__name__, str(exc)
                ),
            )
            return

        if self.conversion_worker is not None and self.conversion_worker.isRunning():
            return

        transform_json = {
            "mode": "user_georeference" if geo_transform is not None else "direct",
            "local_coordinates": bool(self.local_crs_checkbox.isChecked()),
            "source_srid": source_srid,
            "target_srid": srid,
            "classification_mode": "auto" if auto_detect else "override",
            "import_tag": asset_tag,
            "user_transform": (
                {
                    "dx": geo_transform.dx,
                    "dy": geo_transform.dy,
                    "dz": geo_transform.dz,
                    "rotation": geo_transform.rotation,
                    "scale": geo_transform.scale,
                    "pivot": list(geo_transform.pivot),
                }
                if geo_transform is not None
                else None
            ),
        }
        kwargs = {
            "file_path": ifc_file,
            "db_url": db_url,
            "srid": srid,
            "schema": schema,
            "drop_tables": self.drop_checkbox.isChecked() or force_drop,
            "source_srid": source_srid,
            "room_type": None,
            "asset_tag": asset_tag,
            "is_corridor": False,
            "room_overrides": room_overrides,
            "default_room_type": default_room_type,
            "auto_detect": auto_detect,
            "geo_transform": geo_transform,
            "transform_json": transform_json,
        }
        self.status_label.setText(u"Converting IFC model...")
        self._set_conversion_running(True)
        self.conversion_worker = _ConversionWorker(process_ifc, kwargs, self)
        self.conversion_worker.succeeded.connect(
            lambda: self._on_conversion_succeeded(ifc_file, db_url, schema, srid)
        )
        self.conversion_worker.failed.connect(self._on_conversion_failed)
        self.conversion_worker.finished.connect(
            self.conversion_worker.deleteLater
        )
        self.conversion_worker.start()

    def _on_conversion_succeeded(self, ifc_file, db_url, schema, srid):
        self._set_conversion_running(False)
        self.status_label.setText(u"Conversion completed successfully!")
        QMessageBox.information(
            self, u"Success", u"IFC model converted to PostGIS successfully."
        )

        self.load_into_qgis(db_url)
        self.screenshot_button.setEnabled(True)
        self.reparse_button.setEnabled(True)
        self.save_bookmarks()

        if self.zoning_checkbox.isChecked():
            self.run_room_analysis(ifc_file, db_url, schema, srid)

    def _on_conversion_failed(self, message):
        self._set_conversion_running(False)
        self.status_label.setText(u"Conversion failed: {0}".format(message))
        QMessageBox.critical(self, u"Error", u"Conversion failed: {0}".format(message))

    def run_room_analysis(self, ifc_file, db_url, schema, srid):
        """Run room analysis on spaces from the loaded IFC dataset."""
        self.status_label.setText(u"Running room analysis...")
        QgsApplication.processEvents()

        try:
            results = analyze_spaces(ifc_file, db_url, schema, srid)
            if results:
                stats = results["room_stats"]
                total = stats["total_spaces"]
                lines = [
                    u"Room Analysis Results:",
                    u"---------------------",
                    u"Total spaces analyzed: {0}".format(total),
                    u"",
                    u"Spaces by room type:",
                ]
                for label, count in sorted(
                    stats["by_type"].items(), key=lambda item: (-item[1], item[0])
                ):
                    lines.append(u"  {0}: {1}".format(label, count))
                self.zoning_text.setPlainText("\n".join(lines))
                self.zoning_text.setVisible(True)
                self.log_label.setVisible(False)
        except Exception as e:
            self.iface.messageBar().pushWarning(
                u"Room Analysis", u"Analysis completed with warnings: {0}".format(str(e))
            )
            self.log_text.setPlainText(u"Room analysis completed with warnings.")
            self.log_text.setVisible(True)
            self.log_label.setVisible(True)
            self.zoning_text.setVisible(False)

    def take_screenshot(self):
        """Save an image of the QGIS map canvas with the loaded layers."""
        canvas = self.iface.mapCanvas()
        if not canvas:
            self.iface.messageBar().pushWarning(
                u"Screenshot", u"No map canvas available.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, u"Save Screenshot", u"ifc_model.png", u"PNG Image (*.png)")
        if not path:
            return
        if not path.lower().endswith(u".png"):
            path += u".png"

        try:
            pixmap = canvas.grab()
            if pixmap.isNull() or not pixmap.save(path, u"PNG"):
                raise RuntimeError(u"the canvas could not be captured")
            QMessageBox.information(
                self,
                u"Screenshot",
                u"Screenshot saved to:\n{0}".format(path),
            )
        except Exception as exc:
            self.iface.messageBar().pushWarning(
                u"Screenshot", u"Could not capture map canvas: {0}".format(str(exc)))

    def reparse_ifc(self):
        """Re-run the IFC conversion with current dialog settings.

        Allows users to re-convert the IFC file without restarting QGIS.
        Useful if CRS or other settings were changed after initial conversion.
        """
        self.status_label.setText(u"Re-parsing IFC model...")
        self.run_conversion()

    def _bookmarks_path(self):
        import os

        settings_dir = QgsApplication.qgisSettingsDirPath()
        return os.path.join(settings_dir, u"ifc2postgis_bookmarks.json")

    def save_bookmarks(self):
        """Save bookmarks to the user's QGIS profile directory."""
        import json

        try:
            with open(self._bookmarks_path(), u"w", encoding=u"utf-8") as f:
                json.dump(self.bookmarks, f)
        except (OSError, TypeError) as exc:
            self.iface.messageBar().pushWarning(
                u"Bookmarks", u"Could not save bookmarks: {0}".format(str(exc))
            )

    def load_bookmarks(self):
        """Load bookmarks from the user's QGIS profile directory."""
        import json
        import os

        bookmarks_path = self._bookmarks_path()
        if os.path.exists(bookmarks_path):
            try:
                with open(bookmarks_path, encoding=u"utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                return []
        return []

    def update_crs(self):
        """Open a dialog to change the CRS/SRID and re-run conversion."""
        from qgis.PyQt.QtWidgets import (
            QComboBox,
            QDialog,
            QVBoxLayout,
            QLabel,
        )

        dlg = QDialog(self)
        dlg.setWindowTitle(u"Change CRS/SRID")
        dlg_layout = QVBoxLayout(dlg)

        info = QLabel(u"Select new CRS/SRID for the IFC conversion:")
        dlg_layout.addWidget(info)

        crs_combo = QComboBox()
        common_crs = [
            (u"EPSG:4326", u"WGS84 (Latitude/Longitude)"),
            (u"EPSG:3857", u"Web Mercator"),
            (u"EPSG:27700", u"British National Grid"),
            (u"EPSG:26910", u"NAD83 / UTM zone 10N"),
            (u"EPSG:26911", u"NAD83 / UTM zone 11N"),
            (u"0", u"Local Cartesian coordinates (SRID 0)"),
        ]
        for code, desc in common_crs:
            crs_combo.addItem(desc, code)

        # Preselect the current setting.
        if self.local_crs_checkbox.isChecked() or not self.crs_widget.isEnabled():
            current_code = u"0"
        else:
            current_code = u"EPSG:{0}".format(self.crs_widget.crs().postgisSrid())
        for i, (code, _desc) in enumerate(common_crs):
            if code == current_code:
                crs_combo.setCurrentIndex(i)
                break

        dlg_layout.addWidget(crs_combo)

        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.accepted.connect(dlg.accept)
        btn_box.rejected.connect(dlg.reject)
        dlg_layout.addWidget(btn_box)

        if dlg.exec_() != QDialog.Accepted:
            return

        selected_code = crs_combo.currentData()
        if selected_code == u"0":
            self.local_crs_checkbox.setChecked(True)
            self.update_crs_widget(True)
        else:
            crs = QgsCoordinateReferenceSystem(selected_code)
            if not crs.isValid():
                QMessageBox.critical(
                    self, u"Error", u"Invalid CRS selected: {0}".format(selected_code))
                return
            self.crs_widget.setCrs(crs)
            self.local_crs_checkbox.setChecked(False)
            self.update_crs_widget(False)

        self._update_crs_info_label()
        self.clear_georeferencing()
        self.run_conversion()

    def load_into_qgis(self, db_url):
        """Load the converted tables into QGIS as map layers.

        Loads the spatial hierarchy tables plus the triangulated mesh
        (3D model surfaces) and the vertex point cloud, then opens the 3D
        map view so the model is visible in three dimensions.
        """
        schema = self.schema_input.text().strip() or u"public"
        self._remove_loaded_layers()
        parsed = urlparse(db_url)
        database = (parsed.path or u"").lstrip(u"/")
        host = parsed.hostname or u"localhost"
        port = str(parsed.port or 5432)
        user = unquote(parsed.username) if parsed.username else u""
        password = unquote(parsed.password) if parsed.password else u""
        params = dict(parse_qsl(parsed.query)) if parsed.query else {}

        layers = [
            (u"ifc_site", u"IFC Sites"),
            (u"ifc_building", u"IFC Buildings"),
            (u"ifc_storey", u"IFC Storeys"),
            (u"ifc_space", u"IFC Spaces"),
            (u"ifc_mesh", u"IFC 3D Model (Mesh)"),
            (u"ifc_pointcloud", u"IFC Point Cloud"),
        ]

        loaded_tables = []
        for table_name, title in layers:
            try:
                layer = self._build_layer(
                    host, port, database, user, password, params, schema, table_name, title
                )
            except Exception as exc:
                self.iface.messageBar().pushWarning(
                    u"Layer", u"Could not build {0}: {1}".format(table_name, str(exc))
                )
                continue

            if layer is not None and layer.isValid():
                QgsProject.instance().addMapLayer(layer)
                self.loaded_layers.append(layer)
                loaded_tables.append(table_name)
                if table_name == u"ifc_pointcloud":
                    self.pointcloud_layer = layer
                elif table_name == u"ifc_mesh":
                    self.mesh_layer = layer

        if not loaded_tables:
            # None of the tables worked - suggest checking the database.
            import re

            safe_schema = (
                schema
                if schema and re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", schema)
                else "public"
            )
            self.iface.messageBar().pushCritical(
                u"Error",
                u"No IFC layers could be loaded. Please check: "
                u"(1) the schema name is correct, "
                u"(2) the tables exist, "
                u"(3) the database URL includes the correct credentials/sslmode. "
                u"Target schema: {0}".format(safe_schema),
            )
            return

        # Open the 3D view so the mesh/point cloud render in 3D.
        self._open_3d_view()

    def _remove_loaded_layers(self):
        project = QgsProject.instance()
        for layer in self.loaded_layers:
            if layer is None:
                continue
            try:
                project.removeMapLayer(layer.id())
            except Exception:
                pass
        self.loaded_layers = []
        self.pointcloud_layer = None
        self.mesh_layer = None

    def _build_layer(
        self, host, port, database, user, password, params, schema, table_name, title
    ):
        """Create a PostGIS vector layer for one table, or None if missing."""
        uri = QgsDataSourceUri()
        uri.setConnection(host, port, database, user, password)
        for key, value in params.items():
            uri.setParam(key, value)
        uri.setDataSource(schema, table_name, u"geom", u"", u"id")
        uri.setUseEstimatedMetadata(True)

        layer = QgsVectorLayer(uri.uri(), title, u"postgres")
        if not layer.isValid():
            return None

        try:
            if table_name == u"ifc_pointcloud":
                layer.renderer().symbol().setSize(1.5)
                layer.renderer().symbol().setOpacity(0.7)
            elif table_name == u"ifc_mesh":
                layer.setOpacity(0.85)
        except Exception:
            pass
        return layer

    def _open_3d_view(self):
        """Best-effort: open the QGIS 3D map view for the loaded model."""
        try:
            if hasattr(self.iface, u"open3DMapView"):
                self.iface.open3DMapView()
            elif hasattr(self.iface, u"createNew3DMapView"):
                self.iface.createNew3DMapView()
        except Exception:
            # 3D view is optional; the 2D layers are already loaded.
            pass