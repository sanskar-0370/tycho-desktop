param(
    [string]$Message = "chore(sync): handoff $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
)

$ErrorActionPreference = "Stop"

function Invoke-Step {
    param([string]$Label, [scriptblock]$Action)
    Write-Host "`n==> $Label" -ForegroundColor Cyan
    & $Action
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED: $Label (exit code $LASTEXITCODE)" -ForegroundColor Red
        exit $LASTEXITCODE
    }
}

Invoke-Step "Lint (ruff)" { ruff check src tests }
Invoke-Step "Type-check (mypy --strict)" { mypy --strict src tests }
Invoke-Step "Tests (pytest)" { pytest -v }

$dirty = git status --porcelain
if ($dirty) {
    Invoke-Step "Stage changes" { git add -A }
    Invoke-Step "Check staged files for secrets" { python scripts/check_secrets.py }
    Invoke-Step "Commit changes" { git commit -m $Message }
} else {
    Write-Host "`n==> Working tree clean (skipping commit)" -ForegroundColor Yellow
}

Invoke-Step "Push to origin" { git push }

Write-Host "`nAll checks passed and synced to GitHub." -ForegroundColor Green