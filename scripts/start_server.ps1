param(
    [int]$Port = 8000,
    [switch]$OpenBrowser
)

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$runtimeDir = Join-Path $projectDir 'runtime'
$pidPath = Join-Path $runtimeDir 'server.pid'
$stdoutPath = Join-Path $runtimeDir 'server.log'
$stderrPath = Join-Path $runtimeDir 'server-error.log'
$pythonPath = Join-Path $projectDir 'backend\venv\Scripts\python.exe'
$siteUrl = "http://localhost:$Port"
$healthUrl = "http://127.0.0.1:$Port/api/health"

function Test-TravelTrackerHealth {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl -TimeoutSec 2
        return $response.StatusCode -eq 200
    }
    catch {
        return $false
    }
}

function Test-LocalPortOpen {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $connection = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if (-not $connection.AsyncWaitHandle.WaitOne(500)) {
            return $false
        }
        $client.EndConnect($connection)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $client.Close()
    }
}

if (Test-TravelTrackerHealth) {
    Write-Host "Travel Tracker is already running at $siteUrl."
    if ($OpenBrowser) {
        Start-Process $siteUrl
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw "Python was not found in the virtual environment: $pythonPath"
}

if (Test-LocalPortOpen) {
    throw "Port $Port is already used by another application."
}

New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
Remove-Item -LiteralPath $stdoutPath, $stderrPath -Force -ErrorAction SilentlyContinue

$arguments = @(
    '-m', 'uvicorn', 'backend.main:app',
    '--host', '127.0.0.1',
    '--port', $Port.ToString()
)
$startParams = @{
    FilePath = $pythonPath
    ArgumentList = $arguments
    WorkingDirectory = $projectDir
    WindowStyle = 'Hidden'
    RedirectStandardOutput = $stdoutPath
    RedirectStandardError = $stderrPath
    PassThru = $true
}

$serverProcess = Start-Process @startParams
Set-Content -LiteralPath $pidPath -Value $serverProcess.Id -Encoding ASCII

for ($attempt = 0; $attempt -lt 40; $attempt++) {
    if (Test-TravelTrackerHealth) {
        Write-Host "Travel Tracker started successfully: $siteUrl"
        if ($OpenBrowser) {
            Start-Process $siteUrl
        }
        exit 0
    }

    if ($serverProcess.HasExited) {
        $errorLog = if (Test-Path -LiteralPath $stderrPath) {
            Get-Content -Raw -LiteralPath $stderrPath
        }
        else {
            'No error log was generated.'
        }
        throw "The web server exited unexpectedly.`n$errorLog"
    }

    Start-Sleep -Milliseconds 500
    $serverProcess.Refresh()
}

Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $pidPath -Force -ErrorAction SilentlyContinue
throw "Website startup timed out. See $stderrPath."
