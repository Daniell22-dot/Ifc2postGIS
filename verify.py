import zipfile
z = zipfile.ZipFile(r'D:\Ifc2postGIS\ifc2postgis_qgis\ifc2postgis_qgis.zip')
print('=== Final Verification ===')
print('Has .pyc:', any('.pyc' in n for n in z.namelist()))
print('Has __pycache__:', any('__pycache__' in n for n in z.namelist()))
print()

critical = ['__init__.py', 'metadata.txt', 'plugin.py', 'ifc2postgis/__init__.py']
for f in critical:
    ok = f in z.namelist()
    print('  ' + f + ':', 'OK' if ok else 'MISSING')

# Check dialog.py content
dialog = z.read('ifc2postgis_qgis/ifc2postgis/dialog.py').decode('utf-8')
print()
print('dialog.py validation:')
print('  has re.import:', 'import re' in dialog)
print('  has safe_schema:', 'safe_schema' in dialog)

z.close()
EOF