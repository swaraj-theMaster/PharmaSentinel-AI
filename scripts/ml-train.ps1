# Stage 9: trains the three Isolation Forest models (delivery legs, purchase requests, pharmacy weeks) on the
# synthetic dataset, chooses each threshold on the validation organisations, evaluates ONCE on the untouched
# test organisations and compares with the existing rules. Results: backend\exports\evaluation_reports\
#   scripts\ml-train.ps1              -> trains + evaluates, saves new model versions (NOT active yet)
#   scripts\ml-train.ps1 -Activate    -> also makes the new versions active (validated first)
# Run scripts\ml-generate.ps1 first. Restart the backend afterwards so it loads the newly active models.
param([ValidateSet('small', 'medium', 'full')][string]$Mode = 'full', [int]$Seed = 20261201, [switch]$Activate)
. "$PSScriptRoot\common.ps1"
$ds = Join-Path $Backend "exports\research_datasets\$Mode-s$Seed"
if (-not (Test-Path $ds)) { Fail "Dataset $Mode-s$Seed not found. Run scripts\ml-generate.ps1 -Mode $Mode -Seed $Seed first." }
Write-Step "Training and evaluating on $Mode-s$Seed"
$a = @('train', '--dataset', "$Mode-s$Seed"); if ($Activate) { $a += '--activate' }
Invoke-BackendModule 'ml' $a
Write-Host "`nDone. Metrics, plots and per-scenario results: backend\exports\evaluation_reports\" -ForegroundColor Green
