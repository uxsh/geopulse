# GeoPulse backend startup script
#
# Automates the one-time setup and startup of the GeoPulse backend:
#   1. Copies .env.example to .env if .env is missing
#   2. Starts PostgreSQL/PostGIS/pgRouting and Redis via Docker Compose
#   3. Enables the postgis and pgrouting extensions
#   4. Imports the Andorra OSM road graph (osmium + osm2pgrouting)
#   5. Adds graph/spatial indexes and applies the bootstrap schema
#   6. Installs Python dependencies
#   7. Imports OSM service places
#   8. Starts the FastAPI server with uvicorn
#
# Prerequisites: Docker Compose, Python 3.10+, an Andorra OSM extract
#   (andorra-latest.osm.pbf) in the data/ folder.
#
# Usage:
#   .\backend\start-backend.ps1
#
# Re-run after the first run: the script skips already-completed setup steps
# and starts (or restarts) the API server.

$ErrorActionPreference = "Stop"
$PSScriptRoot = Resolve-Path $PSScriptRoot
$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$envFile = Join-Path $repoRoot ".env"
$envExample = Join-Path $repoRoot ".env.example"
$dataDir = Join-Path $repoRoot "data"
$osmPbf = Join-Path $dataDir "andorra-latest.osm.pbf"
$osmXml = Join-Path $dataDir "andorra-latest.osm"
$venvDir = Join-Path $PSScriptRoot ".venv"
$pythonExe = Join-Path $venvDir "Scripts" "python.exe"
$requirements = Join-Path $repoRoot "requirements.txt"
$bootstrapSql = Join-Path $PSScriptRoot "sql" "bootstrap.sql"

Write-Host "== GeoPulse backend startup ==" -ForegroundColor Cyan
Write-Host "Repository root: $repoRoot" -ForegroundColor Gray

# ---------------------------------------------------------------------------
# Step 0: Prerequisite checks
# ---------------------------------------------------------------------------
function Test-Command($name) {
    return (Get-Command $name -ErrorAction SilentlyContinue) -ne $null
}

if (-not (Test-Command "docker")) {
    Write-Error "Docker is not installed or not on PATH. Install Docker Desktop and try again."
}
if (-not (Test-Command "docker compose")) {
    Write-Error "Docker Compose is not available. Install Docker Compose and try again."
}
if (-not (Test-Command "python")) {
    Write-Error "Python is not installed or not on PATH. Install Python 3.10+ and try again."
}

if (-not (Test-Path $osmPbf)) {
    Write-Error "OSM extract not found at $osmPbf. Download andorra-latest.osm.pbf from Geofabrik into the data/ folder."
}

# ---------------------------------------------------------------------------
# Step 1: Configure environment file
# ---------------------------------------------------------------------------
if (-not (Test-Path $envFile)) {
    Write-Host "Copying .env.example to .env ..." -ForegroundColor Cyan
    Copy-Item $envExample $envFile
} else {
    Write-Host ".env already exists; skipping copy." -ForegroundColor Gray
}

# ---------------------------------------------------------------------------
# Step 2: Start Docker Compose services
# ---------------------------------------------------------------------------
Write-Host "Starting Docker Compose services ..." -ForegroundColor Cyan
Push-Location $repoRoot
try {
    docker compose up -d --wait
} finally {
    Pop-Location
}

# ---------------------------------------------------------------------------
# Step 3: Enable PostGIS and pgRouting extensions
# ---------------------------------------------------------------------------
Write-Host "Enabling PostGIS and pgRouting extensions ..." -ForegroundColor Cyan
docker exec geopulse_db psql -U geopulse -d geopulse `
    -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pgrouting;" `
    | Out-Null

# ---------------------------------------------------------------------------
# Step 4: Import the road graph
# ---------------------------------------------------------------------------
if (-not (Test-Path $osmXml)) {
    Write-Host "Converting OSM PBF to XML with osmium ..." -ForegroundColor Cyan
    docker run --rm -v "${dataDir}:/data" ibus/osmium-tool:latest osmium cat /data/andorra-latest.osm.pbf -o /data/andorra-latest.osm
} else {
    Write-Host "OSM XML already present; skipping osmium conversion." -ForegroundColor Gray
}

Write-Host "Loading road graph into PostgreSQL with osm2pgrouting ..." -ForegroundColor Cyan
docker run --rm -v "${dataDir}:/data" --network geopulse_default iboates/osm2pgrouting:latest `
    -f /data/andorra-latest.osm -d geopulse -U geopulse -W change-me -h db -p 5432 --clean `
    | Out-Null

# ---------------------------------------------------------------------------
# Step 5: Add indexes and apply bootstrap schema
# ---------------------------------------------------------------------------
Write-Host "Adding graph and spatial indexes ..." -ForegroundColor Cyan
docker exec geopulse_db psql -U geopulse -d geopulse `
    -c "CREATE INDEX IF NOT EXISTS idx_ways_source ON ways(source);" `
    -c "CREATE INDEX IF NOT EXISTS idx_ways_target ON ways(target);" `
    -c "CREATE INDEX IF NOT EXISTS idx_ways_geom ON ways USING GIST(the_geom);" `
    -c "CREATE INDEX IF NOT EXISTS idx_vertices_geom ON ways_vertices_pgr USING GIST(the_geom);" `
    -c "ANALYZE ways; ANALYZE ways_vertices_pgr;" `
    | Out-Null

Write-Host "Applying bootstrap schema ..." -ForegroundColor Cyan
Get-Content $bootstrapSql | docker exec -i geopulse_db psql -v ON_ERROR_STOP=1 -U geopulse -d geopulse `
    | Out-Null

# ---------------------------------------------------------------------------
# Step 6: Install Python dependencies
# ---------------------------------------------------------------------------
if (-not (Test-Path $pythonExe)) {
    Write-Host "Creating Python virtual environment ..." -ForegroundColor Cyan
    python -m venv $venvDir
}

Write-Host "Installing Python dependencies ..." -ForegroundColor Cyan
& $pythonExe -m pip install -r $requirements | Out-Null

# ---------------------------------------------------------------------------
# Step 7: Import OSM service places
# ---------------------------------------------------------------------------
Write-Host "Importing OSM service places ..." -ForegroundColor Cyan
Push-Location $PSScriptRoot
try {
    & $pythonExe -m app.import_places
} finally {
    Pop-Location
}

# ---------------------------------------------------------------------------
# Step 8: Start the API server
# ---------------------------------------------------------------------------
Write-Host "Starting FastAPI server on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Push-Location $PSScriptRoot
try {
    & $pythonExe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
} finally {
    Pop-Location
}
