# Stage 9: scores every observation of a synthetic dataset with the ACTIVE models (the same server-side
# inference code the app uses) and prints how many were flagged, per kind. The full evaluation with
# held-out test metrics is part of scripts\ml-train.ps1.
param([ValidateSet('small', 'medium', 'full')][string]$Mode = 'full', [int]$Seed = 20261201)
. "$PSScriptRoot\common.ps1"
Write-Step "Batch inference with the active models on $Mode-s$Seed"
Invoke-BackendModule 'ml' @('batch', '--dataset', "$Mode-s$Seed")
