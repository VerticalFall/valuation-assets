Add-Type -AssemblyName System.Drawing

$outDir = Join-Path $PSScriptRoot "assets"
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }
$icoPath = Join-Path $outDir "stop.ico"

function New-RoundRectPath([single]$x, [single]$y, [single]$w, [single]$h, [single]$r) {
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $d = [single](2 * $r)
    $path.AddArc($x, $y, $d, $d, 180, 90)
    $path.AddArc(($x + $w - $d), $y, $d, $d, 270, 90)
    $path.AddArc(($x + $w - $d), ($y + $h - $d), $d, $d, 0, 90)
    $path.AddArc($x, ($y + $h - $d), $d, $d, 90, 90)
    $path.CloseFigure()
    return $path
}

function New-IconBitmap([int]$s) {
    $bmp = New-Object System.Drawing.Bitmap($s, $s)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $g.Clear([System.Drawing.Color]::Transparent)

    $m = [single]($s * 0.055)
    $rect = New-Object System.Drawing.RectangleF($m, $m, [single]($s - 2 * $m), [single]($s - 2 * $m))
    $shape = New-RoundRectPath $rect.X $rect.Y $rect.Width $rect.Height ([single]($s * 0.22))
    $c1 = [System.Drawing.Color]::FromArgb(255, 226, 74, 74)
    $c2 = [System.Drawing.Color]::FromArgb(255, 165, 22, 30)
    $brush = New-Object System.Drawing.Drawing2D.LinearGradientBrush($rect, $c1, $c2, [single]90)
    $g.FillPath($brush, $shape)

    $penW = [single]([Math]::Max(1.4, $s * 0.095))
    $pen = New-Object System.Drawing.Pen([System.Drawing.Color]::White, $penW)
    $pen.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
    $pen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
    $cx = [single]($s / 2.0)
    $cy = [single]($s * 0.545)
    $radius = [single]($s * 0.275)
    $arcRect = New-Object System.Drawing.RectangleF(([single]($cx - $radius)), ([single]($cy - $radius)), ([single](2 * $radius)), ([single](2 * $radius)))
    $g.DrawArc($pen, $arcRect, 300, 300)
    $glyphTop = [single]($s * 0.185)
    $glyphBottom = [single]($cy - $radius * 0.15)
    $g.DrawLine($pen, $cx, $glyphTop, $cx, $glyphBottom)

    $pen.Dispose()
    $brush.Dispose()
    $shape.Dispose()
    $g.Dispose()
    return $bmp
}

function New-DibEntry([System.Drawing.Bitmap]$bmp) {
    $s = $bmp.Width
    $rect = New-Object System.Drawing.Rectangle(0, 0, $s, $s)
    $lock = $bmp.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::ReadOnly, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $stride = $lock.Stride
    $pixels = New-Object byte[] ($stride * $s)
    [System.Runtime.InteropServices.Marshal]::Copy($lock.Scan0, $pixels, 0, $pixels.Length)
    $bmp.UnlockBits($lock)

    $maskRow = [int]([Math]::Floor(($s + 31) / 32) * 4)
    $mask = New-Object byte[] $maskRow

    $ms = New-Object System.IO.MemoryStream
    $bw = New-Object System.IO.BinaryWriter($ms)
    $bw.Write([uint32]40)
    $bw.Write([int32]$s)
    $bw.Write([int32]($s * 2))
    $bw.Write([uint16]1)
    $bw.Write([uint16]32)
    $bw.Write([uint32]0)
    $bw.Write([uint32]($s * $s * 4))
    $bw.Write([int32]0)
    $bw.Write([int32]0)
    $bw.Write([uint32]0)
    $bw.Write([uint32]0)
    for ($y = $s - 1; $y -ge 0; $y--) {
        $bw.Write($pixels, ($y * $stride), ($s * 4))
    }
    for ($y = 0; $y -lt $s; $y++) {
        $bw.Write($mask)
    }
    $bw.Flush()
    $bytes = $ms.ToArray()
    $bw.Dispose()
    $ms.Dispose()
    return ,$bytes
}

$sizes = @(256, 128, 64, 48, 32, 24, 16)
$entries = New-Object System.Collections.ArrayList
foreach ($s in $sizes) {
    $bmp = New-IconBitmap $s
    $data = New-DibEntry $bmp
    $bmp.Dispose()
    [void]$entries.Add([pscustomobject]@{ Size = $s; Data = $data })
}

$ms = New-Object System.IO.MemoryStream
$bw = New-Object System.IO.BinaryWriter($ms)
$bw.Write([uint16]0)
$bw.Write([uint16]1)
$bw.Write([uint16]$entries.Count)
$offset = 6 + 16 * $entries.Count
foreach ($e in $entries) {
    $dim = 0
    if ($e.Size -lt 256) { $dim = $e.Size }
    $bw.Write([byte]$dim)
    $bw.Write([byte]$dim)
    $bw.Write([byte]0)
    $bw.Write([byte]0)
    $bw.Write([uint16]1)
    $bw.Write([uint16]32)
    $bw.Write([uint32]$e.Data.Length)
    $bw.Write([uint32]$offset)
    $offset += $e.Data.Length
}
foreach ($e in $entries) { $bw.Write([byte[]]$e.Data) }
$bw.Flush()
[System.IO.File]::WriteAllBytes($icoPath, $ms.ToArray())
$bw.Dispose()
$ms.Dispose()

Write-Output ("ICO=" + $icoPath)
Write-Output ("BYTES=" + (Get-Item $icoPath).Length)
