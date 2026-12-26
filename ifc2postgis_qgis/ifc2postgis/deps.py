"""Automatic dependency bootstrap for the ifc2postgis QGIS plugin."""

import importlib
import os
import subprocess
import sys

MODULE_REQUIREMENTS = (
    ("ifcopenshell", "ifcopenshell>=0.8,<1.0"),
    ("lark.exceptions", "lark>=1.1,<2.0"),
    ("psycopg2", "psycopg2-binary>=2.9,<3.0"),
    ("pyproj", "pyproj>=3.0,<4.0"),
)


def dependency_dir():
    try:
        from qgis.core import QgsApplication

        base = QgsApplication.qgisSettingsDirPath()
    except Exception:
        base = os.path.expanduser(u"~")
    version = u"py{0}{1}".format(sys.version_info.major, sys.version_info.minor)
    return os.path.join(base, "python", "dependencies", version)


def _apply_dependency_path():
    target = dependency_dir()
    if target not in sys.path:
        sys.path.insert(0, target)
    sys.path_importer_cache.clear()
    importlib.invalidate_caches()
    return target


def missing_modules():
    missing = []
    for module_name, requirement in MODULE_REQUIREMENTS:
        try:
            importlib.import_module(module_name)
        except ImportError:
            missing.append((module_name, requirement))
    return missing


def _hidden_startupinfo():
    if os.name != "nt":
        return None
    from subprocess import (
        STARTF_USESHOWWINDOW,
        STARTF_USESTDHANDLES,
        STARTUPINFO,
        SW_HIDE,
    )

    info = STARTUPINFO()
    info.dwFlags |= STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW
    info.wShowWindow = SW_HIDE
    return info


def _run_pip(args, parent=None):
    startupinfo = _hidden_startupinfo()
    try:
        from qgis.core import QgsApplication
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QApplication, QProgressDialog

        app = QApplication.instance()
    except ImportError:
        app = None

    if app is None:
        result = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            startupinfo=startupinfo,
        )
        return result.returncode == 0, result.stdout.decode(
            "utf-8", errors="replace"
        )

    dialog = QProgressDialog(
        u"Installing ifc2postgis dependencies...", u"Cancel", 0, 0, parent
    )
    dialog.setWindowModality(Qt.WindowModal)
    dialog.setMinimumDuration(0)
    dialog.show()

    process = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        startupinfo=startupinfo,
    )
    chunks = []
    while True:
        QgsApplication.processEvents()
        try:
            output, _ = process.communicate(timeout=0.1)
            text = output.decode("utf-8", errors="replace").strip()
            if text:
                chunks.append(text)
                dialog.setLabelText(text[-300:])
        except subprocess.TimeoutExpired:
            pass
        if dialog.wasCanceled():
            process.kill()
        if process.poll() is not None:
            break
    dialog.close()
    return process.returncode == 0, u"\n".join(chunks)


def ensure_dependencies(parent=None, force=False):
    target = _apply_dependency_path()
    missing = missing_modules()
    if not missing and not force:
        return True, u""

    selected = MODULE_REQUIREMENTS if force else missing
    requirements = []
    for _module, requirement in selected:
        if requirement not in requirements:
            requirements.append(requirement)

    os.makedirs(target, exist_ok=True)
    args = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--upgrade",
        "--disable-pip-version-check",
        "--timeout",
        "30",
        "--retries",
        "1",
        "--target",
        target,
    ] + requirements
    ok, output = _run_pip(args, parent=parent)
    sys.path_importer_cache.clear()
    importlib.invalidate_caches()

    still_missing = missing_modules()
    if ok and not still_missing:
        return True, u""

    names = u", ".join(name for name, _req in still_missing)
    detail = output.strip()[-1000:]
    return False, u"Failed to install dependencies ({0}): {1}".format(
        names or u"unknown", detail
    )
