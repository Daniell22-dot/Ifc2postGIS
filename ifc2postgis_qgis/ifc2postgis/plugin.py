# -*- coding: utf-8 -*-
"""Main plugin class for ifc2postgis-QGIS."""

import os

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction


class Ifc2postgisQgisPlugin:
    """QGIS plugin that provides a GUI for ifc2postgis conversion tool."""

    def __init__(self, iface):
        """Constructor.

        :param iface: An interface instance that will be passed to the plugin
                      which provides the hook by which you can manipulate the QGIS
                      application at runtime.
        :type iface: QgisInterface
        """
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.actions = []

    def initGui(self):
        """Create the menu entry and toolbar icon for the plugin."""
        main_window = self.iface.mainWindow()
        icon = QIcon(os.path.join(self.plugin_dir, u"icon.png"))
        self.action = QAction(icon, u"&IFC to PostGIS", main_window)
        self.action.setObjectName(u"ifc2postgisAction")
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu(u"&BIM Tools", self.action)
        self.iface.addToolBarIcon(self.action)
        self.actions.append(self.action)

        self.deps_action = QAction(u"&Install/Repair Dependencies", main_window)
        self.deps_action.setObjectName(u"ifc2postgisDependenciesAction")
        self.deps_action.triggered.connect(self.install_dependencies)
        self.iface.addPluginToMenu(u"&BIM Tools", self.deps_action)
        self.actions.append(self.deps_action)

    def install_dependencies(self):
        """Reinstall or repair the Python dependencies used by the plugin."""
        from qgis.PyQt.QtWidgets import QMessageBox

        from .deps import ensure_dependencies

        ok, detail = ensure_dependencies(
            parent=self.iface.mainWindow(), force=True
        )
        if ok:
            QMessageBox.information(
                self.iface.mainWindow(),
                u"ifc2postgis Dependencies",
                u"All required dependencies are installed and ready.",
            )
        else:
            QMessageBox.warning(
                self.iface.mainWindow(),
                u"ifc2postgis Dependencies",
                detail,
            )

    def unload(self):
        """Removes the plugin menu item and toolbar icon from QGIS."""
        for action in self.actions:
            self.iface.removePluginMenu(u"&BIM Tools", action)
            self.iface.removeToolBarIcon(action)
        self.actions = []

    def run(self):
        """Run the plugin's main dialog."""
        from .dialog import Ifc2postgisDialog

        self.dlg = Ifc2postgisDialog(self.iface, self.iface.mainWindow())
        self.dlg.show()
        self.dlg.raise_()
        self.dlg.activateWindow()
