# Stage 9: model lifecycle (trusted local model store backend\ml\models only).
#   scripts\ml-models.ps1                                        -> list versions and which one is active
#   scripts\ml-models.ps1 -Validate -Kind shipment -Version <v>  -> checksum + feature schema + loadable
#   scripts\ml-models.ps1 -Activate -Kind shipment -Version <v>  -> activate (also used to roll back)
# Kinds: shipment, order, pharmacy_week. Restart the backend after activating.
param([switch]$Validate, [switch]$Activate,
      [ValidateSet('shipment', 'order', 'pharmacy_week')][string]$Kind, [string]$Version)
. "$PSScriptRoot\common.ps1"
if ($Validate -or $Activate) {
  if (-not $Kind -or -not $Version) { Fail 'Give -Kind and -Version (run scripts\ml-models.ps1 for the list).' }
  $cmd = if ($Activate) { 'activate' } else { 'validate' }
  Invoke-BackendModule 'ml' @($cmd, '--kind', $Kind, '--version', $Version)
} else {
  Invoke-BackendModule 'ml' @('models')
}
