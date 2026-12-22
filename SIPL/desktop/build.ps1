# Rebuild from this directory with the .NET Framework 4.8 compiler on Windows x64.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
Push-Location -LiteralPath $root
try {
    & $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /debug- /win32icon:desktop\SignalDesk.ico /win32manifest:desktop\windows.manifest /out:SIPL.exe /reference:System.dll /reference:System.Core.dll /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:Microsoft.Web.WebView2.Core.dll /reference:Microsoft.Web.WebView2.WinForms.dll desktop\SignalDesk.cs
    if ($LASTEXITCODE -ne 0) { throw "Desktop build failed" }
}
finally { Pop-Location }
