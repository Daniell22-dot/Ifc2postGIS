# Build the QGIS plugin ZIP using the Python builder in fix_zip.py.
# Produces ifc2postgis.zip with a single top-level "ifc2postgis" folder.

$python = Join-Path $PSScriptRoot 'venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = 'python'
}

& $python (Join-Path $PSScriptRoot 'fix_zip.py')
