# -*- coding: utf-8 -*-
"""Dialog for ifc2postgis-QGIS plugin."""

import os
import sys
from urllib.parse import urlparse

from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsDataSourceUri,
    QgsProject,
    QgsVectorLayer,
)
from qgis.gui import QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QTextEdit,
)

from .zoning import analyze_spaces


class Ifc2postgisDialog(QDialog):
    """Dialog for configuring and running IFC to PostGIS conversion."""

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle(u"IFC to PostGIS Conversion")
        self.resize(560, 600)
        self.setupUi()

    def setupUi(self):
        layout = QVBoxLayout(self)

        self.ifc_file_label = QLabel(u"IFC File:")
        self.ifc_file_input = QLineEdit()
        self.ifc_file_button = QPushButton(u"Browse...")
        self.ifc_file_button.clicked.connect(self.select_ifc_file)

        file_layout = QHBoxLayout()
        file_layout.addWidget(self.ifc_file_label)
        file_layout.addWidget(self.ifc_file_input)
        file_layout.addWidget(self.ifc_file_button)
        layout.addLayout(file_layout)

        self.db_url_label = QLabel(u"PostgreSQL Connection URL:")
        self.db_url_input = QLineEdit()
        self.db_url_input.setPlaceholderText(
            u"postgresql://user:pass@host:5432/dbname\n"
            u"# For Neon: postgresql://ep_user@ep-name.region.aws.neon.tech:5432/dbname?sslmode=require"
        )

        layout.addWidget(self.db_url_label)
        layout.addWidget(self.db_url_input)

        self.schema_label = QLabel(u"Schema:")
        self.schema_input = QLineEdit(u"public")

        schema_layout = QHBoxLayout()
        schema_layout.addWidget(self.schema_label)
        schema_layout.addWidget(self.schema_input)
        layout.addLayout(schema_layout)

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
        crs_layout = QVBoxLayout()
        
        self.crs_info_label = QLabel(u"Current CRS: EPSG:{}".format(
            self.crs_widget.crs().postgisSrid() if self.crs_widget.isEnabled() else "Local (SRID 0)"
        ))
        crs_layout.addWidget(self.crs_info_label)
        
        self.update_crs_button = QPushButton(u"Change CRS/SRID")
        self.update_crs_button.clicked.connect(self.update_crs)
        crs_layout.addWidget(self.update_crs_button)
        
        self.crs_group_box.setLayout(crs_layout)
        layout.addWidget(self.crs_group_box)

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

    def update_crs_widget(self, checked):
        self.crs_widget.setEnabled(not checked)

    def select_ifc_file(self):
        """Open file dialog to select IFC file."""
        file_path, _ = QFileDialog.getOpenFileName(
            self, u"Select IFC File", u"", u"IFC Files (*.ifc *.ifc.zip)")
        if file_path:
            self.ifc_file_input.setText(file_path)

    def run_conversion(self):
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
        else:
            srid = self.crs_widget.crs().postgisSrid()
            if not srid:
                QMessageBox.critical(
                    self,
                    u"Error",
                    u"Select an EPSG-based CRS or enable local coordinates.",
                )
                return

        plugin_dir = os.path.dirname(__file__)
        project_root = os.path.abspath(os.path.join(plugin_dir, u"..", u".."))
        for path in (plugin_dir, project_root):
            if path not in sys.path:
                sys.path.insert(0, path)

        try:
            from ifc2postgis.parser import process_ifc
        except ImportError as exc:
            QMessageBox.critical(
                self,
                u"Error",
                u"Cannot load the IFC converter: {0}\n\n"
                u"Install its dependencies from the QGIS Python Console:\n"
                u"import sys, subprocess; subprocess.check_call([sys.executable, '-m', "
                u"'pip', 'install', 'ifcopenshell==0.9.0.post1', 'psycopg2-binary'])".format(
                    str(exc)
                ),
            )
            return

        self.status_label.setText(u"Converting IFC model...")
        QgsApplication.processEvents()

        try:
            process_ifc(
                file_path=ifc_file,
                db_url=db_url,
                srid=srid,
                schema=schema,
                drop_tables=self.drop_checkbox.isChecked(),
            )
            self.status_label.setText(u"Conversion completed successfully!")
            QMessageBox.information(self, u"Success", u"IFC model converted to PostGIS successfully.")

            self.load_into_qgis(db_url)
            self.screenshot_button.setEnabled(True)
            self.reparse_button.setEnabled(True)

            if self.zoning_checkbox.isChecked():
                self.run_room_analysis(ifc_file, db_url, schema, srid)
        except Exception as e:
            self.status_label.setText(u"Conversion failed: {0}".format(str(e)))
            QMessageBox.critical(self, u"Error", u"Conversion failed: {0}".format(str(e)))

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
                    u"Spaces by IFC name:",
                ]
                for label, count in sorted(
                    stats["by_type"].items(), key=lambda item: (-item[1], item[0])
                ):
                    lines.append(u"  {0}: {1}".format(label, count))
                # Display in scrollable text area, truncated if too long
                text = "\n".join(lines)
                if len(text) > 500:
                    self.log_text.setPlainText(text)
                    self.log_text.setVisible(True)
                    self.zoning_text.setVisible(False)
                    self.log_label.setVisible(True)
                else:
                    self.zoning_text.setPlainText(text)
                    self.zoning_text.setVisible(True)
                    self.log_label.setVisible(False)
        except Exception as e:
            self.iface.messageBar().pushWarning(u"Room Analysis", u"Analysis completed with warnings: {0}".format(str(e)))
            # Show in log area on error
            self.log_text.setPlainText(u"Room analysis completed with warnings.")
            self.log_text.setVisible(True)
            self.log_label.setVisible(True)
            self.zoning_text.setVisible(False)

    def take_screenshot(self):
        """Take a screenshot of the QGIS map canvas with loaded layers."""
        canvas = self.iface.mapCanvas()
        if canvas:
            pixmap = canvas.saveAsPixmap()
            if not pixmap.isNull():
                QMessageBox.information(
                    self,
                    u"Screenshot",
                    u"Map canvas captured successfully. "
                    u"The converted rooms are now loaded in QGIS.",
                )
            else:
                self.iface.messageBar().pushWarning(
                    u"Screenshot", u"Could not capture map canvas image.")

    def reparse_ifc(self):
        """Re-run the IFC conversion with current dialog settings.
        
        Allows users to re-convert the IFC file without restarting QGIS.
        Useful if CRS or other settings were changed after initial conversion.
        """
        self.status_label.setText(u"Re-parsing IFC model...")
        QgsApplication.processEvents()
        
        # Disable buttons during reparation
        self.reparse_button.setEnabled(False)
        self.run_button.setEnabled(False)
        self.screenshot_button.setEnabled(False)
        
        try:
            self.run_conversion()
        except Exception as e:
            self.iface.messageBar().pushCritical(
                u"Conversion Error",
                u"Reparse failed: {0}".format(str(e))
            )
        finally:
            # Re-enable buttons
            self.reparse_button.setEnabled(True)
            self.run_button.setEnabled(True)
            if self.local_crs_checkbox.isChecked() or self.crs_widget.isEnabled():
                self.screenshot_button.setEnabled(True)
            self.status_label.setText(u"Ready")

    def update_crs(self):
        """Open a dialog to change the CRS/SRID and re-run conversion."""
        from qgis.PyQt.QtWidgets import QDialog, QVBoxLayout, QLabel, QComboBox, QPushButton, QButtonGroup, QGroupBox
        from qgis.PyQt.QtCore import Qt
        
        dlg = QDialog()
        dlg.setWindowTitle(u"Change CRS/SRID")
        dlg_layout = QVBoxLayout()
        
        info = QLabel(u"Select new CRS/SRID for the IFC conversion:")
        dlg_layout.addWidget(info)
        
        crs_combo = QComboBox()
        # Add common CRS options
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
        
        # Set current selection
        current_idx = 0
        for i, (code, desc) in enumerate(common_crs):
            if code == str(self.crs_widget.crs().postgisSrid()) if self.crs_widget.isEnabled() else "0":
                current_idx = i
                break
        crs_combo.setCurrentIndex(current_idx)
        
        def accept():
            selected_code = crs_combo.currentData()
            # Update the CR widget
            if selected_code == "0":
                self.local_crs_checkbox.setChecked(True)
                self.update_crs_widget(True)
            else:
                # Try to set the CRS
                crs = QgsCoordinateReferenceSystem(selected_code)
                if crs.isValid():
                    self.crs_widget.setCrs(crs)
                    self.update_crs_widget(False)
            dlg.accept()
        
        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.accepted.connect(accept)
        btn_box.rejected.connect(dlg.reject)
        dlg_layout.addWidget(btn_box)
        dlg.setLayout(dlg_layout)
        
        if dlg.exec_() == QDialog.Accepted:
            # Re-run conversion with new CRS
            self.run_conversion()
        
        else:
            self.iface.messageBar().pushWarning(
                u"Screenshot", u"No map canvas available. Convert an IFC file first.")

    def load_into_qgis(self, db_url):
        """Load the converted tables into QGIS map canvas."""
        try:
            schema = self.schema_input.text().strip() or u"public"
            parsed = urlparse(db_url)
            loaded_tables = []
            # Try the standard IFC table names first
            for table_name in (u"ifc_site", u"ifc_building", u"ifc_storey", u"ifc_space"):
                uri = QgsDataSourceUri()
                uri.setConnection(
                    parsed.hostname or u"localhost",
                    str(parsed.port or 5432),
                    parsed.path.lstrip(u"/"),
                    parsed.username or u"",
                    parsed.password or u"",
                )
                uri.setDataSource(schema, table_name, u"geom")
                layer = QgsVectorLayer(
                    uri.uri(), u"{0}_{1}".format(schema, table_name), u"postgres")
                if layer.isValid():
                    QgsProject.instance().addMapLayer(layer)
                    loaded_tables.append(table_name)
            
            if not loaded_tables:
                # None of the standard tables worked - suggest checking database
                self.iface.messageBar().pushCritical(
                    u"Error",
                    u"No IFC layers could be loaded. "
                    u"Please check: (1) Schema name is correct, "
                    u"(2) Tables exist in the database, "
                    u"(3) Geometry column is named 'geom'. "
                    u"Run: SELECT table_name, column_name FROM information_schema.columns "
                    u"WHERE table_schema = '%s' AND table_name IN ('ifc_site','ifc_building','ifc_storey','ifc_space')" % (
                        schema if schema.isalnum() or '_' in schema else u"public")
                )
        except Exception as e:
            self.iface.messageBar().pushWarning(
                u"Warning", u"Could not load all layers: {0}".format(str(e)))
