$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) { throw 'Could not start the Cloud Economics app. Check Docker Desktop and the build output.' }
    Write-Output 'Dashboard: http://localhost:8501'
    Write-Output 'Assignment Floci: http://localhost:4567'
}
finally { Pop-Location }
