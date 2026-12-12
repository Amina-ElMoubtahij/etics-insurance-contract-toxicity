<#
.SYNOPSIS
    Démarre toute la stack ETICS (Oracle Free 23c Docker + Backend FastAPI + Frontend React Vite).

.DESCRIPTION
    Usage :
        .\start_etics.ps1             # Démarre Oracle, initialise le schéma si vide, lance API + Frontend
        .\start_etics.ps1 -Seed       # Initialise/complète si besoin ou avec -Reset -Seed pour recharger les données test
        .\start_etics.ps1 -Reset -Seed # Réinitialise complètement Oracle avec les 13 tables + données Sanlam de test
#>

[CmdletBinding()]
param(
    [switch]$Reset,
    [switch]$Seed,
    [int]$ApiPort = 8000,
    [int]$FrontendPort = 5173
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Error "Environnement virtuel introuvable ($PythonExe). Créez-le avec : python -m venv .venv ; .\.venv\Scripts\pip install -r requirements.txt"
}

if (-not (Test-Path (Join-Path $RepoRoot ".env"))) {
    Write-Warning "Fichier .env absent. Copiez .env.example vers .env et renseignez vos identifiants Oracle / LLM."
}

Write-Host "[1/4] Vérification de Docker..." -ForegroundColor Cyan
docker info | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Error "Docker Desktop ne semble pas démarré. Lancez Docker Desktop puis réessayez."
}

Write-Host "[2/4] Démarrage d'Oracle Free 23c (docker compose up -d)..." -ForegroundColor Cyan
docker compose up -d
if ($LASTEXITCODE -ne 0) {
    Write-Error "Échec de docker compose up -d."
}

$containerId = (docker compose ps -q oracle).Trim()
if (-not $containerId) {
    Write-Error "Impossible de trouver le conteneur Oracle."
}

Write-Host "Attente que Oracle devienne 'healthy'..." -ForegroundColor DarkCyan
$maxWaitSec = 180
$elapsed = 0
while ($elapsed -lt $maxWaitSec) {
    $health = (docker inspect --format "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}" $containerId).Trim()
    if ($health -eq "healthy") {
        Write-Host "Oracle est prêt (healthy)." -ForegroundColor Green
        break
    }
    Start-Sleep -Seconds 3
    $elapsed += 3
}
if ($elapsed -ge $maxWaitSec) {
    Write-Error "Timeout : Oracle n'est pas devenu healthy après ${maxWaitSec}s. Vérifiez : docker compose logs oracle"
}

Write-Host "[3/4] Vérification du schéma Oracle..." -ForegroundColor Cyan
$tableCountRaw = & $PythonExe -c "
import oracledb
from config.settings import settings
conn = oracledb.connect(user=settings.oracle_user, password=settings.oracle_password, dsn=settings.oracle_dsn)
cur = conn.cursor()
cur.execute('SELECT COUNT(*) FROM user_tables')
print(cur.fetchone()[0])
conn.close()
"
$tableCount = 0
[int]::TryParse(($tableCountRaw | Select-Object -Last 1).Trim(), [ref]$tableCount) | Out-Null

if ($Reset) {
    $initArgs = @("-m", "src.database.init_db", "--reset")
    if ($Seed) { $initArgs += "--seed" }
    Write-Host "Réinitialisation du schéma Oracle ($($initArgs -join ' '))..." -ForegroundColor Yellow
    & $PythonExe @initArgs
    if ($LASTEXITCODE -ne 0) { Write-Error "Échec de init_db." }
} elseif ($tableCount -eq 0) {
    $initArgs = @("-m", "src.database.init_db")
    if ($Seed) { $initArgs += "--seed" }
    Write-Host "Base vide détectée : création des 13 tables ($($initArgs -join ' '))..." -ForegroundColor Yellow
    & $PythonExe @initArgs
    if ($LASTEXITCODE -ne 0) { Write-Error "Échec de init_db." }
} else {
    Write-Host "Schéma Oracle déjà présent ($tableCount tables conservées)." -ForegroundColor Green
}

Write-Host "[4/4] Lancement du backend FastAPI (port $ApiPort) et du frontend Vite (port $FrontendPort)..." -ForegroundColor Cyan

$BackendCmd = "Set-Location '$RepoRoot'; & '$PythonExe' -m uvicorn src.api.main:app --host 0.0.0.0 --port $ApiPort --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $BackendCmd

$FrontendDir = Join-Path $RepoRoot "frontend"
if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "Installation des dépendances frontend (npm install)..." -ForegroundColor Yellow
    Push-Location $FrontendDir
    npm install
    Pop-Location
}

$FrontendCmd = "Set-Location '$FrontendDir'; `$env:VITE_API_URL='http://localhost:$ApiPort'; npm run dev -- --port $FrontendPort"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $FrontendCmd

Write-Host ""
Write-Host "==========================================================" -ForegroundColor Green
Write-Host " ETICS est démarré en mode réel !" -ForegroundColor Green
Write-Host " - Interface React : http://localhost:$FrontendPort" -ForegroundColor White
Write-Host " - API & Swagger   : http://localhost:$ApiPort/docs" -ForegroundColor White
Write-Host "==========================================================" -ForegroundColor Green
