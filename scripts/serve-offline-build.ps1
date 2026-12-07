# Stage 11: serves the OFFLINE release web build (no CDN; map, fonts and icons bundled) on http://localhost:7358.
#   scripts\serve-offline-build.ps1          -> serve the existing frontend\build\web
#   scripts\serve-offline-build.ps1 -Build   -> stop the server, CLEAN build (API mode), then serve
# The clean build always stops the server first and deletes build\web and .dart_tool\flutter_build, because a
# build over files that are being served can leave the icon font missing. scripts\stop-all.ps1 stops this server.
param([switch]$Build)
. "$PSScriptRoot\common.ps1"
Assert-Python
$web = Join-Path $Frontend 'build\web'

function Stop-OfflineServer {
  $conns = Get-NetTCPConnection -LocalPort $OfflineWebPort -State Listen -ErrorAction SilentlyContinue
  foreach ($pid2 in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
    $proc = Get-Process -Id $pid2 -ErrorAction SilentlyContinue
    if ($proc -and @('python', 'python3') -contains $proc.ProcessName.ToLower()) {
      Stop-Process -Id $pid2 -Force -Confirm:$false
      Write-Ok "Stopped the offline build server (pid $pid2)"
    } elseif ($proc) {
      Fail "Port $OfflineWebPort is used by '$($proc.ProcessName)' (pid $pid2) - not ours."
    }
  }
  for ($i = 0; $i -lt 20 -and (Test-Port $OfflineWebPort); $i++) { Start-Sleep -Milliseconds 250 }
}

if ($Build) {
  Write-Step 'Clean offline release build (API mode, no CDN)'
  Stop-OfflineServer
  Push-Location $Frontend
  try {
    Remove-Item -Recurse -Force 'build\web', '.dart_tool\flutter_build' -ErrorAction SilentlyContinue
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    flutter build web --release --no-web-resources-cdn --dart-define=APP_MODE=api `
      --dart-define=API_BASE_URL=http://127.0.0.1:8000/api/v1 --dart-define=AUTH_EMULATOR_HOST=127.0.0.1:9099 `
      --dart-define=FIREBASE_PROJECT_ID=$ProjectId
    $code = $LASTEXITCODE; $ErrorActionPreference = $old
    if ($code) { Fail 'flutter build web failed.' }
  } finally { Pop-Location }
  $icons = Join-Path $web 'assets\fonts\MaterialIcons-Regular.otf'
  if (-not (Test-Path $icons) -or (Get-Item $icons).Length -lt 1000) { Fail 'The icon font is missing from the build.' }
  Write-Ok "Built; icon font $((Get-Item $icons).Length) bytes"
}

if (-not (Test-Path (Join-Path $web 'index.html'))) { Fail 'No build found - run with -Build first.' }
if (Test-Port $OfflineWebPort) { Write-Ok "Already serving on http://localhost:$OfflineWebPort"; return }
Start-Process -FilePath $Python -ArgumentList @('-m', 'http.server', "$OfflineWebPort", '--bind', '127.0.0.1',
  '--directory', $web) -WindowStyle Minimized | Out-Null
Wait-Port $OfflineWebPort 'offline build server' 20
Write-Ok "Offline build: http://localhost:$OfflineWebPort (needs the backend from scripts\start-all.ps1)"
