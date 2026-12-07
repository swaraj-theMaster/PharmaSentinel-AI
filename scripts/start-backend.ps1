# Starts the FastAPI backend on http://127.0.0.1:8000 (docs: /docs), connected
# to the local emulators only.
. "$PSScriptRoot\common.ps1"
Assert-Setup
Assert-DevEmulators
Set-EmulatorEnv
$env:API_HOST = '127.0.0.1'; $env:API_PORT = '8000'
Set-LedgerEnv  # Stage 8: local Besu network (127.0.0.1 only) + deployment manifest
if (Test-Port 8000) { Fail 'Port 8000 is already in use - is the backend already running? (scripts\stop-all.ps1 stops it)' }
Push-Location $Backend
try {
  Write-Host 'FastAPI backend: http://127.0.0.1:8000   API docs: http://127.0.0.1:8000/docs   (Ctrl+C stops it)' -ForegroundColor Green
  & $Python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally { Pop-Location }
