# Shows each Besu node: running, block height, peers, validators (local RPC only).
. "$PSScriptRoot\common.ps1"
$null = Invoke-BesuNet @('status')
if (Test-Path $BesuManifest) { $m = Get-Content $BesuManifest -Raw | ConvertFrom-Json; Write-Ok "Contract $($m.contractAddress) on chain $($m.chainId) (deployed in block $($m.deployBlock))" }
