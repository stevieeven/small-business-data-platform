param([switch]$Check)
$ErrorActionPreference = "Stop"
$ProjectRoot = $PSScriptRoot

Write-Host "[1/3] Checking existing PostgreSQL infrastructure..."
$HealthStatus = docker inspect --format='{{.State.Health.Status}}' small_business_postgres
if ($LASTEXITCODE -ne 0 -or $HealthStatus -ne "healthy") {
    throw "PostgreSQL must be running and healthy. Deploy infrastructure separately."
}

Write-Host "[2/3] Running pipeline..."
$Runner = Join-Path $ProjectRoot "scripts\run_pipeline.py"
if ($Check) {
    python $Runner --check
} else {
    python $Runner
}
if ($LASTEXITCODE -ne 0) {
    throw "Data pipeline failed."
}
Write-Host "[3/3] Completed successfully."
