<#
.SYNOPSIS
    FinAlly - start the app (Windows).

.DESCRIPTION
    Builds the image if it is missing, runs the container with the database
    volume mounted, waits for the backend to report healthy, and opens a browser.

    Idempotent: running it twice on a healthy container is a no-op that just
    reprints the URL. The database lives in the 'finally-data' volume and is
    never touched by this script.

.EXAMPLE
    .\scripts\start_windows.ps1
    .\scripts\start_windows.ps1 -Build
    .\scripts\start_windows.ps1 -NoBrowser
#>
[CmdletBinding()]
param(
    # Force a rebuild of the image and recreate the container.
    [switch]$Build,
    # Do not open a browser window.
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'

$Image     = 'finally:latest'
$Container = 'finally'
$Volume    = 'finally-data'
$Port      = 8000
$Url       = "http://localhost:$Port"

$RootDir = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $RootDir '.env'

function Write-Info { param([string]$Message) Write-Host "  $Message" }

function Stop-WithError {
    param([string]$Message)
    Write-Host ''
    Write-Host "ERROR: $Message" -ForegroundColor Red
    Write-Host ''
    exit 1
}

# Exact-match the container name. A bare '--filter name=finally' is a SUBSTRING
# match and would also match a container named 'finally-test'.
function Get-ContainerId {
    param([switch]$IncludeStopped)
    $nameFilter = 'name=^' + $Container + '$'
    if ($IncludeStopped) {
        $id = docker ps -a --quiet --filter $nameFilter
    } else {
        $id = docker ps --quiet --filter $nameFilter
    }
    if ($LASTEXITCODE -ne 0) { return '' }
    if ($null -eq $id) { return '' }
    return ($id | Out-String).Trim()
}

Write-Host ''
Write-Host 'FinAlly - AI Trading Workstation' -ForegroundColor Yellow
Write-Host ''

# --- Preflight ---------------------------------------------------------------
$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($null -eq $docker) {
    Stop-WithError 'Docker is not installed. Get it at https://docs.docker.com/get-docker/'
}

docker info 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Stop-WithError "Docker is installed but the daemon isn't running. Start Docker Desktop and try again."
}

if (-not (Test-Path -LiteralPath $EnvFile)) {
    Stop-WithError @"
No .env file found at $EnvFile
       Create one from the template:

           Copy-Item .env.example .env

       Then add your OPENROUTER_API_KEY (needed for the AI chat panel).
       Prices and trading work without any keys - the simulator is the default.
"@
}

# --- Build (only when missing, or when asked) --------------------------------
docker image inspect $Image 2>$null | Out-Null
$imageExists = ($LASTEXITCODE -eq 0)

if ($Build -or (-not $imageExists)) {
    Write-Info "Building $Image (first build takes a few minutes)..."
    docker build -t $Image $RootDir
    if ($LASTEXITCODE -ne 0) { Stop-WithError 'Docker build failed. See the output above.' }
} else {
    Write-Info "Image $Image already built (use -Build to rebuild)."
}

# --- Run ---------------------------------------------------------------------
$running  = Get-ContainerId
$existing = Get-ContainerId -IncludeStopped

if ($running -and (-not $Build)) {
    Write-Info "Container '$Container' is already running."
} else {
    if ($existing) {
        Write-Info "Removing the previous '$Container' container (the volume is kept)..."
        docker rm --force $Container | Out-Null
    }

    Write-Info "Starting '$Container'..."
    docker run --detach `
        --name $Container `
        --restart unless-stopped `
        --publish "$($Port):8000" `
        --volume "$($Volume):/app/db" `
        --env-file $EnvFile `
        $Image | Out-Null

    if ($LASTEXITCODE -ne 0) { Stop-WithError 'Failed to start the container. See the output above.' }
}

# --- Wait for health ---------------------------------------------------------
Write-Info 'Waiting for the backend to come up...'
$ready = $false
foreach ($attempt in 1..60) {
    try {
        $response = Invoke-WebRequest -Uri "$Url/api/health" -UseBasicParsing -TimeoutSec 3
        if ($response.StatusCode -eq 200) { $ready = $true; break }
    } catch {
        # Not up yet. If the container died on boot, stop waiting and show why.
        if (-not (Get-ContainerId)) {
            Write-Host ''
            docker logs --tail 40 $Container
            Stop-WithError 'The container exited during startup. Logs above.'
        }
    }
    Start-Sleep -Seconds 1
}

if (-not $ready) {
    Write-Info "Still starting - give it a moment, then reload $Url"
}

Write-Host ''
Write-Host "  FinAlly is running at  $Url" -ForegroundColor Green
Write-Host ''
Write-Info "Logs:  docker logs -f $Container"
Write-Info 'Stop:  .\scripts\stop_windows.ps1'
Write-Host ''

# --- Browser -----------------------------------------------------------------
if (-not $NoBrowser) {
    Start-Process $Url | Out-Null
}
