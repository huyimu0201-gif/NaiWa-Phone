# SPDX-License-Identifier: Apache-2.0
# Export the four transparent illustrations into deployment-sized RGBA textures.
# The resulting PNGs ship with the project. Routine builds do not need GDI+.
[CmdletBinding()]
param([switch]$Check)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$root = Split-Path -Parent $PSScriptRoot
foreach ($species in @('dragon', 'clawd', 'whale', 'cat')) {
    $source = Join-Path $root "brand/pets/$species.png"
    $target = Join-Path $root "desktop/pets/$species.png"
    $image = [System.Drawing.Bitmap]::FromFile($source)
    $bitmap = [System.Drawing.Bitmap]::new(256, 256, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $options = [System.Drawing.Imaging.ImageAttributes]::new()
    $result = [System.IO.MemoryStream]::new()
    try {
        if ($image.Width -ne $image.Height -or $image.Width -lt 1024) {throw "Unexpected master for $species"}
        $graphics.CompositingMode = 'SourceCopy'
        $graphics.InterpolationMode = 'HighQualityBicubic'
        $graphics.PixelOffsetMode = 'Half'
        $options.SetWrapMode('TileFlipXY')
        $box = [System.Drawing.Rectangle]::new(0, 0, 256, 256)
        $graphics.DrawImage($image, $box, 0, 0, $image.Width, $image.Height,
            [System.Drawing.GraphicsUnit]::Pixel, $options)
        $bitmap.Save($result, [System.Drawing.Imaging.ImageFormat]::Png)
        $bytes = $result.ToArray()
        if ($Check) {
            if (![System.Linq.Enumerable]::SequenceEqual($bytes, [System.IO.File]::ReadAllBytes($target))) {
                throw "Unexpected runtime texture for $species"
            }
        } else {
            [System.IO.File]::WriteAllBytes($target, $bytes)
        }
        Write-Output "$species 256x256 RGBA $($bytes.Length) bytes"
    } finally {
        $result.Dispose()
        $options.Dispose()
        $graphics.Dispose()
        $bitmap.Dispose()
        $image.Dispose()
    }
}
