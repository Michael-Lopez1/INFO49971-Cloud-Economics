$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    docker compose stop
    if ($LASTEXITCODE -ne 0) { throw 'Could not stop the Cloud Economics services.' }
    Write-Output 'Cloud Economics services stopped. Project data has been preserved.'
}
finally { Pop-Location }
