# Starts the Flutter web app in Chrome.
#   scripts\start-frontend.ps1          -> Emulator/API mode (local backend + emulators)
#   scripts\start-frontend.ps1 -Mock    -> Mock mode (offline Stage 1/2 prototype)
param([switch]$Mock)
. "$PSScriptRoot\common.ps1"
Push-Location $Frontend
try {
  if ($Mock) {
    Write-Host "Starting Flutter in MOCK mode on http://localhost:$WebPort" -ForegroundColor Green
    flutter run -d chrome --web-port $WebPort --dart-define=APP_MODE=mock
  } else {
    if (-not (Test-Port 8000)) { Write-Warn2 'The backend (port 8000) is not running yet - the app will show a connection message until it is.' }
    Write-Host "Starting Flutter in EMULATOR/API mode on http://localhost:$WebPort" -ForegroundColor Green
    flutter run -d chrome --web-port $WebPort --dart-define=APP_MODE=api `
      --dart-define=API_BASE_URL=http://127.0.0.1:8000/api/v1 --dart-define=AUTH_EMULATOR_HOST=127.0.0.1:9099 `
      --dart-define=FIREBASE_PROJECT_ID=$ProjectId
  }
} finally { Pop-Location }
