<#
.SYNOPSIS
    FinAlly - stop the app (Windows).

.DESCRIPTION
    Stops and removes the container. The 'finally-data' volume - your portfolio,
    trades and chat history - is deliberately NOT removed, so restarting picks
    up exactly where you left off.

    To wipe the database:  docker volume rm finally-data

    Idempotent: safe to run when nothing is running.

.EXAMPLE
    .\scripts\stop_windows.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$Container = 'finally'
$Volume    = 'finally-data'

function Write-Info { param([string]$Message) Write-Host "  $Message" }

function Stop-WithError {
    param([string]$Message)
    Write-Host ''
    Write-Host "ERROR: $Message" -ForegroundColor Red
    Write-Host ''
    exit 1
}

# Exact-match the name (a bare name filter is a substring match).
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
Write-Host 'FinAlly - stopping' -ForegroundColor Yellow
Write-Host ''

$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($null -eq $docker) {
    Stop-WithError 'Docker is not installed, so there is nothing to stop.'
}

docker info 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Stop-WithError "Docker is installed but the daemon isn't running - nothing to stop."
}

$existing = Get-ContainerId -IncludeStopped

if (-not $existing) {
    Write-Info "No '$Container' container found - nothing to do."
} else {
    # 'rm --force' would also stop it, but stopping first lets the app shut down
    # cleanly (cancel the snapshot task, stop the market data source).
    if (Get-ContainerId) {
        Write-Info "Stopping '$Container'..."
        docker stop $Container | Out-Null
    }
    Write-Info 'Removing the container...'
    docker rm $Container | Out-Null
    Write-Info 'Stopped.'
}

Write-Host ''
Write-Info "Your data is safe in the '$Volume' volume."
Write-Info 'Restart with: .\scripts\start_windows.ps1'
Write-Host ''
