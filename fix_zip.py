"""Build the installable QGIS plugin ZIP.

The archive contains a single top-level folder named exactly like the
plugin (``ifc2postgis``) so QGIS and the QGIS Plugin Repository accept it.
The converter package (``ifc2postgis`` at the repository root) is bundled
inside the plugin as ``core`` and all plugin imports are relative, so the
plugin works regardless of where the folder is installed.
"""

import os
import re
import zipfile

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
PLUGIN_NAME = "ifc2postgis"
EXPECTED_VERSION = "0.2.0"
PLUGIN_SOURCE = os.path.join(REPO_ROOT, "ifc2postgis_qgis", PLUGIN_NAME)
CORE_SOURCE = os.path.join(REPO_ROOT, "ifc2postgis")

OUTPUTS = [
    os.path.join(REPO_ROOT, "ifc2postgis.zip"),
    os.path.join(REPO_ROOT, "ifc2postgis_qgis", "ifc2postgis.zip"),
]


def _walk(source, skip_dirs=()):
    for root, dirs, files in os.walk(source):
        dirs[:] = [d for d in dirs if d != "__pycache__" and d not in skip_dirs]
        for filename in files:
            if filename.endswith(".pyc"):
                continue
            full_path = os.path.join(root, filename)
            relative = os.path.relpath(full_path, source)
            yield full_path, relative.replace(os.sep, "/")


def build():
    license_path = os.path.join(REPO_ROOT, "LICENSE")

    for output in OUTPUTS:
        if os.path.exists(output):
            os.remove(output)
        os.makedirs(os.path.dirname(output), exist_ok=True)

        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            # Plugin UI files (plugin.py, dialog.py, zoning.py, ...).
            for full_path, relative in _walk(
                PLUGIN_SOURCE, skip_dirs=("core", "ifc2postgis")
            ):
                archive.write(
                    full_path, "{0}/{1}".format(PLUGIN_NAME, relative)
                )

            # Converter package, always sourced from the canonical package
            # so the bundled copy cannot drift.
            for full_path, relative in _walk(CORE_SOURCE):
                archive.write(
                    full_path,
                    "{0}/core/{1}".format(PLUGIN_NAME, relative),
                )

            if os.path.exists(license_path):
                archive.write(
                    license_path, "{0}/LICENSE".format(PLUGIN_NAME)
                )

        print("Built {0}".format(output))


def verify():
    output = OUTPUTS[0]
    with zipfile.ZipFile(output) as archive:
        names = archive.namelist()
        metadata = archive.read(
            "{0}/metadata.txt".format(PLUGIN_NAME)
        ).decode("utf-8")
        init_source = archive.read(
            "{0}/__init__.py".format(PLUGIN_NAME)
        ).decode("utf-8")
        sources = {
            name: archive.read(name).decode("utf-8")
            for name in names
            if name.startswith("{0}/".format(PLUGIN_NAME)) and name.endswith(".py")
        }
        text_sources = dict(sources)
        text_sources["{0}/metadata.txt".format(PLUGIN_NAME)] = metadata

    required = [
        "{0}/__init__.py".format(PLUGIN_NAME),
        "{0}/metadata.txt".format(PLUGIN_NAME),
        "{0}/plugin.py".format(PLUGIN_NAME),
        "{0}/dialog.py".format(PLUGIN_NAME),
        "{0}/core/__init__.py".format(PLUGIN_NAME),
        "{0}/core/parser.py".format(PLUGIN_NAME),
        "{0}/core/database.py".format(PLUGIN_NAME),
        "{0}/core/transform.py".format(PLUGIN_NAME),
    ]
    missing = [name for name in required if name not in names]
    pycache = [name for name in names if "__pycache__" in name or name.endswith(".pyc")]
    nested_bad = [
        name
        for name in names
        if name.startswith("{0}/{0}/".format(PLUGIN_NAME))
    ]
    absolute_imports = [
        name
        for name, source in sources.items()
        if re.search(r"^\s*(?:from|import)\s+ifc2postgis\b", source, re.MULTILINE)
    ]
    metadata_ok = any(
        line.strip() == "name={0}".format(PLUGIN_NAME)
        for line in metadata.splitlines()
    )
    factory_ok = "from .plugin import Ifc2postgisQgisPlugin" in init_source
    version_ok = (
        any(
            line.strip() == "version={0}".format(EXPECTED_VERSION)
            for line in metadata.splitlines()
        )
        and '__version__ = "{0}"'.format(EXPECTED_VERSION) in init_source
    )
    env_files = [
        name for name in names if ".env" in name or name.endswith(".production")
    ]
    credential_pattern = re.compile(
        r"(?i)postgresql://[^\s]+|"
        r"^\s*(?:[A-Z_]*(?:SECRET|TOKEN|PASSWORD|API_KEY|DSN|DATABASE_URL|DB_URL)"
        r"[A-Z_]*)\s*[:=]\s*[^\s#]+"
    )
    allowed_placeholders = (
        "postgresql://user:password@host:port/dbname",
        "postgresql://user:pass@host:5432/dbname",
        "postgresql://host:5432/dbname",
        "postgresql://USER:PASSWORD@HOST:5432/DBNAME?sslmode=require",
    )
    secret_hits = sorted(
        {
            name
            for name, source in text_sources.items()
            for match in credential_pattern.finditer(source)
            if not any(
                placeholder in match.group(0)
                for placeholder in allowed_placeholders
            )
        }
    )
    compile_errors = []
    for name, source in sources.items():
        try:
            compile(source, name, "exec")
        except SyntaxError as exc:
            compile_errors.append("{0}: {1}".format(name, exc))

    print("files:", len(names))
    print("missing:", missing)
    print("pycache/pyc:", pycache)
    print("nested duplicate:", nested_bad)
    print("absolute ifc2postgis imports:", absolute_imports)
    print("metadata name ok:", metadata_ok)
    print("version ok ({0}):".format(EXPECTED_VERSION), version_ok)
    print("relative classFactory ok:", factory_ok)
    print("env/production files:", env_files)
    print("secret-like literals:", secret_hits)
    print("compile errors:", compile_errors)
    return (
        not missing
        and not pycache
        and not nested_bad
        and not absolute_imports
        and metadata_ok
        and version_ok
        and factory_ok
        and not env_files
        and not secret_hits
        and not compile_errors
    )


if __name__ == "__main__":
    build()
    if not verify():
        raise SystemExit("Plugin package verification failed")
    print("Done")
