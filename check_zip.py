import zipfile
z = zipfile.ZipFile(r"D:\Ifc2postGIS\ifc2postgis_qgis\ifc2postgis_qgis.zip")
names = z.namelist()
print('\n'.join(names))