# Stage 9: creates the SYNTHETIC research dataset (fictional organisations, batches, orders, journeys,
# sensor readings, dispensing statistics and documents with separately stored anomaly labels), then
# validates it (39 checks) and writes the exploratory analysis (tables + charts).
# Nothing is written to Firestore. Output: backend\exports\research_datasets\<mode>-s<seed>\
#   scripts\ml-generate.ps1                    -> full size (150 organisations, ~150k sensor readings)
#   scripts\ml-generate.ps1 -Mode small        -> small, quick (for trying things out)
param([ValidateSet('small', 'medium', 'full')][string]$Mode = 'full', [int]$Seed = 20261201)
. "$PSScriptRoot\common.ps1"
Write-Step "Generating the $Mode synthetic dataset (seed $Seed)"
Invoke-BackendModule 'ml' @('generate', '--mode', $Mode, '--seed', "$Seed")
Write-Step 'Validating it and writing the exploratory analysis'
Invoke-BackendModule 'ml' @('check', '--dataset', "$Mode-s$Seed")
Write-Host "`nDataset ready: backend\exports\research_datasets\$Mode-s$Seed  (eda\ has the charts)" -ForegroundColor Green
