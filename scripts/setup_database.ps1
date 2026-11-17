<#
.SYNOPSIS
    One-off development setup: the dev_gmail login and databases, and .env.

.DESCRIPTION
    Asks for the postgres superuser password, creates the dev_gmail login (with a random
    password) and the dev_gmail and dev_gmail_test databases on this PC's PostgreSQL, then
    writes .env with a new ENCRYPTION_KEY. Skips whatever already exists. Never commit .env.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\setup_database.ps1
#>
[CmdletBinding()]
param(
    [string]$PgBin = 'C:\Program Files\PostgreSQL\15\bin',
    [string]$PgHost = 'localhost'
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $RepoRoot '.env'
$psql = Join-Path $PgBin 'psql.exe'
if (-not (Test-Path $psql)) { throw "psql.exe not found in $PgBin (use -PgBin)." }

$secure = Read-Host 'Password of the postgres superuser' -AsSecureString
$env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
try {
    $exists = & $psql -U postgres -h $PgHost -tAc "SELECT 1 FROM pg_roles WHERE rolname = 'dev_gmail'"
    if ($LASTEXITCODE -ne 0) { throw 'Could not connect as postgres.' }
    if ($exists -eq '1') {
        Write-Host 'The dev_gmail login already exists; keeping it (and .env).' -ForegroundColor Yellow
        if (-not (Test-Path $envFile)) { Write-Host 'No .env: copy .env.example and fill in DATABASE_URL yourself.' -ForegroundColor Yellow }
        return
    }
    # Letters and digits only: the password is part of a URL.
    $password = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 32 | ForEach-Object { [char]$_ })
    & $psql -U postgres -h $PgHost -v ON_ERROR_STOP=1 -v "pw='$password'" -f (Join-Path $PSScriptRoot 'create_database.sql')
    if ($LASTEXITCODE -ne 0) { throw 'Creating the databases failed.' }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

if (Test-Path $envFile) {
    Write-Host '.env already exists: set DATABASE_URL and TEST_DATABASE_URL in it to the dev_gmail login yourself.' -ForegroundColor Yellow
    return
}
Push-Location (Join-Path $RepoRoot 'backend')
try { $key = (& uv run --frozen python -m app.cli generate-key).Trim() } finally { Pop-Location }
(Get-Content (Join-Path $RepoRoot '.env.example')) `
    -replace '^DATABASE_URL=.*', "DATABASE_URL=postgresql://dev_gmail:$password@localhost:5432/dev_gmail" `
    -replace '^TEST_DATABASE_URL=.*', "TEST_DATABASE_URL=postgresql://dev_gmail:$password@localhost:5432/dev_gmail_test" `
    -replace '^ENCRYPTION_KEY=.*', "ENCRYPTION_KEY=$key" `
    -replace '^SESSION_COOKIE_SECURE=.*', 'SESSION_COOKIE_SECURE=false' |
    Set-Content -Encoding ascii $envFile
Write-Host 'Wrote .env. Next: docs/RUN_LOCALLY.md, step 3.' -ForegroundColor Green
