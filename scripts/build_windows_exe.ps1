#!/usr/bin/env pwsh

$ErrorActionPreference = "Stop"
$project_root = Split-Path $PSScriptRoot -Parent
$env:UV_CACHE_DIR = Join-Path $project_root ".uv-cache"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $project_root ".uv-python"

Set-Location $project_root
if (-not (Test-Path (Join-Path $project_root "cti"))) {
    Write-Warning "项目根目录缺少 cti/，打包产物将不包含 GenTL producer。"
}
uv sync --group dev
uv run pyinstaller --clean --noconfirm CalibrateTool.spec
Write-Host "output dir: $project_root\dist\CalibrateTool"
Write-Host "bundled CTI: $project_root\dist\CalibrateTool\_internal\cti"
