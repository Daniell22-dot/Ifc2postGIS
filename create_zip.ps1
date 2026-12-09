$s = 'D:\Ifc2postGIS\ifc2postgis_qgis'
$z = 'D:\Ifc2postGIS\ifc2postgis_qgis\ifc2postgis_qgis.zip'

# Remove existing zip if it exists
if (Test-Path $z) { Remove-Item $z -Force }

# Get the plugin directory
$pluginDir = Join-Path $s 'ifc2postgis_qgis'

# Create a new zip archive using .NET
$zipArchive = New-Object System.IO.Compression.ZipArchive($z, 'Create', [System.IO.Compression.CompressionLevel]::Fast)

# Add all files from the plugin directory, skipping __pycache__
Get-ChildItem -Path $pluginDir -Recurse -File | ForEach-Object {
    $relativePath = $_.FullName.Substring($s.Length + 1)
    # Skip __pycache__ 
    if (-not $relativePath.StartsWith('__pycache__')) {
        try {
            $zipArchive.CreateEntryFromFile($_.FullName, $relativePath) | Out-Null
        } catch {
            # Skip files that can't be added
        }
    }
}

# Add LICENSE at the root level of the zip
$licensePath = Join-Path $s 'LICENSE'
if (Test-Path $licensePath) {
    try {
        $zipArchive.CreateEntryFromFile($licensePath, 'LICENSE') | Out-Null
    } catch {
        # Skip if LICENSE doesn't exist
    }
}

$zipArchive.Dispose()
Write-Host "Zip created successfully: $z"