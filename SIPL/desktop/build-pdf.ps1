[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$meta = Join-Path $env:WINDIR 'System32\WinMetadata'
$compiler = Join-Path $framework 'csc.exe'
$target = Join-Path $PSScriptRoot 'PdfImport.exe'
$source = Join-Path $PSScriptRoot 'PdfImport.cs'
$references = @(
    'System.Runtime', 'System.Runtime.WindowsRuntime', 'System.Runtime.InteropServices.WindowsRuntime',
    'System.Runtime.InteropServices', 'System.ObjectModel', 'System.Threading.Tasks',
    'System.IO', 'System.Collections'
) | ForEach-Object { Join-Path $framework ($_ + '.dll') }
$references += @(
    'Windows.Foundation','Windows.Data','Windows.Graphics',
    'Windows.Globalization','Windows.Storage','Windows.Media','Windows.UI'
) | ForEach-Object { Join-Path $meta ($_ + '.winmd') }
$flags = foreach ($file in $references) {
    if (Test-Path -LiteralPath $file -PathType Leaf) { '/reference:' + $file }
}
$tempAtStart = $env:TEMP
$tmpAtStart = $env:TMP
try {
    $env:TEMP = $env:TMP = $PSScriptRoot
    & $compiler /nologo /target:exe /platform:x64 /optimize+ /warn:4 /codepage:65001 "/out:$target" @flags $source
    if ($LASTEXITCODE -ne 0) { throw 'PdfImport build failed.' }
} finally {
    $env:TEMP = $tempAtStart
    $env:TMP = $tmpAtStart
}
