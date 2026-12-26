<#
.SYNOPSIS
  Single local start command for StockMind (FastAPI backend + Vite frontend).
  Uses .env.local or local Docker PostgreSQL if configured.
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

Write-Host "Starting StockMind FastAPI API on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
$backendProc = Start-Process -FilePath $PythonExe -ArgumentList "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" -WorkingDirectory (Join-Path $Root "backend") -PassThru

try {
    Write-Host "Starting StockMind Vite UI on http://localhost:5173 ..." -ForegroundColor Cyan
    Push-Location (Join-Path $Root "frontend")
    npm.cmd run dev
}
finally {
    if ($backendProc -and -not $backendProc.HasExited) {
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
    Pop-Location -ErrorAction SilentlyContinue
}
