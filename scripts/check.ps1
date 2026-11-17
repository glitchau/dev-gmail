<#
.SYNOPSIS
    Run every check: backend lint, format and tests; frontend lint, types, tests and format.

.DESCRIPTION
    The same checks as CI (.github/workflows/ci.yml), on this PC. Run before each commit;
    a deployment tool can run it before each deploy. Exits non-zero on the first failure.
    Needs the development setup (docs/RUN_LOCALLY.md): uv, backend/.venv, frontend/node_modules,
    and TEST_DATABASE_URL in .env.

.EXAMPLE
    scripts\check.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot

function Say([string]$Text) { Write-Host $Text -ForegroundColor Cyan }
function Fail([string]$Text) { Write-Host $Text -ForegroundColor Red; exit 1 }

function Invoke-Native([string]$What, [scriptblock]$Command) {
    Say $What
    & $Command
    if ($LASTEXITCODE -ne 0) { Fail "$What failed (exit code $LASTEXITCODE)." }
}

$env:PATH = "C:\Program Files\nodejs;$env:PATH"
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { Fail 'uv not found: https://docs.astral.sh/uv/ (or: python -m pip install --user uv).' }
if (-not (Test-Path (Join-Path $RepoRoot 'frontend\node_modules'))) { Fail 'No frontend\node_modules: run npm ci in frontend first.' }

Push-Location (Join-Path $RepoRoot 'backend')
try {
    Invoke-Native 'Backend lint' { & $uv run --frozen ruff check . }
    Invoke-Native 'Backend format' { & $uv run --frozen ruff format --check . }
    Invoke-Native 'Backend tests' { & $uv run --frozen pytest -p no:warnings }
} finally { Pop-Location }

Push-Location (Join-Path $RepoRoot 'frontend')
try {
    Invoke-Native 'Frontend lint' { & npm run --silent lint }
    Invoke-Native 'Frontend types' { & npm run --silent typecheck }
    Invoke-Native 'Frontend tests' { & npm test --silent }
    Invoke-Native 'Frontend format' { & npm run --silent format:check }
} finally { Pop-Location }

Say 'All checks passed.'
