#Requires -Version 5.1
<#
.SYNOPSIS
    Stops the isolated ALTER3D Odoo Docker Compose stack without touching volumes or any other project.
.DESCRIPTION
    Runs `docker compose down` scoped strictly to compose.yaml (project `alter3d-odoo`).
    Never removes named volumes unless -RemoveVolumes is explicitly passed, and never runs prune commands.
#>

[CmdletBinding()]
param(
    [switch]$RemoveVolumes
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$composeFile = Join-Path $workspaceRoot "compose.yaml"

$argsList = @("-f", $composeFile, "--profile", "test", "down", "--remove-orphans")
if ($RemoveVolumes) {
    Write-Warning "Removing alter3d-odoo named volumes as explicitly requested."
    $argsList += "-v"
}

Write-Host "Stopping alter3d-odoo stack via $composeFile ..." -ForegroundColor Cyan
& docker compose @argsList
if ($LASTEXITCODE -ne 0) {
    throw "docker compose down failed with exit code $LASTEXITCODE"
}

Write-Host "alter3d-odoo stack stopped cleanly." -ForegroundColor Green
