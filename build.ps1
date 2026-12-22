[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Archive,
    [string]$Target="release",
    [string]$Python="python"
)
$ErrorActionPreference="Stop"
$archiveFile=(Resolve-Path -LiteralPath $Archive).Path
$destination=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Target)
if(Test-Path -LiteralPath $destination){throw 'Please use a new output directory.'}
Push-Location -LiteralPath $PSScriptRoot
try {
    & $Python -B -X utf8 .\restore_assets.py $archiveFile
    if ($LASTEXITCODE) {throw 'Resource validation failed'}
    & .\SIPL\desktop\build.ps1
    & .\SIPL\desktop\build-pdf.ps1
    & $Python -B -X utf8 .\release.py $destination
    if ($LASTEXITCODE) {throw 'Release build failed'}
    Write-Host "Build verified at $destination"
} finally {
    Pop-Location
}
