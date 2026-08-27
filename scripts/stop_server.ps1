param(
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$pidPath = Join-Path $projectDir 'runtime\server.pid'
$pythonPath = Join-Path $projectDir 'backend\venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $pidPath)) {
    Write-Host 'No Travel Tracker runtime record was found.'
    exit 0
}

$serverPidText = (Get-Content -Raw -LiteralPath $pidPath).Trim()
$serverPid = 0
if (-not [int]::TryParse($serverPidText, [ref]$serverPid)) {
    throw "The PID file is invalid: $pidPath"
}

$serverProcess = Get-Process -Id $serverPid -ErrorAction SilentlyContinue
if (-not $serverProcess) {
    Remove-Item -LiteralPath $pidPath -Force
    Write-Host 'The website is already stopped. The stale runtime record was removed.'
    exit 0
}

$expectedPython = [System.IO.Path]::GetFullPath($pythonPath)
$actualProcess = [System.IO.Path]::GetFullPath($serverProcess.Path)

if ($actualProcess -ne $expectedPython) {
    throw "Refusing to stop PID $serverPid because it is not this project's Python process."
}

Stop-Process -Id $serverPid -Force
Remove-Item -LiteralPath $pidPath -Force
Write-Host "Travel Tracker stopped (PID $serverPid)."
