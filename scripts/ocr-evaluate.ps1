# Stage 9: OCR evaluation on fictional rendered documents (clean, rotated, blurred, noisy, low-contrast,
# unreadable) - character/word error rate, field accuracy and outcome accuracy, with and without the
# OpenCV preprocessing. "development" picks the preprocessing profile; "test" is the final check on
# different layouts. Takes 5-25 minutes. Results: backend\exports\evaluation_reports\ocr-<time>\
param([ValidateSet('development', 'test', 'both')][string]$Split = 'both')
. "$PSScriptRoot\common.ps1"
if (-not (Test-Path $Tesseract)) { Fail 'Tesseract is missing. Run scripts\ocr-setup.ps1 first.' }
Write-Step "OCR evaluation ($Split)"
Invoke-BackendModule 'ocr.evaluate' @('--split', $Split)
