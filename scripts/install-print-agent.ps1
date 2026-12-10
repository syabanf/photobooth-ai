# Memasang agen printer (printer/agent.py) di Windows sebagai Scheduled Task yang jalan saat login.
# Komputer ini tersambung kabel USB ke printer DNP dan sudah memasang driver DNP DS-RX1HS untuk Windows.
#   powershell -ExecutionPolicy Bypass -File scripts\install-print-agent.ps1 -ApiBase https://192.168.11.72
# Butuh: Python 3 (python.org, centang "Add to PATH"), CAMERA_TOKEN di .env, certs\ca.crt (server LAN).
param([string]$ApiBase = "https://localhost")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$envFile = Get-Content .env -ErrorAction Stop
function Read-Env($key) { ($envFile | Where-Object { $_ -match "^$key=" } | Select-Object -First 1) -replace "^$key=", "" }
$token = Read-Env "CAMERA_TOKEN"
if (-not $token) { throw "CAMERA_TOKEN belum diisi di .env" }
$py = (Get-Command python -ErrorAction Stop).Source
$dest = Join-Path $env:LOCALAPPDATA "we-photobooth"
New-Item -ItemType Directory -Force $dest | Out-Null
Copy-Item printer\agent.py (Join-Path $dest "print-agent.py") -Force
if (Test-Path certs\ca.crt) { Copy-Item certs\ca.crt $dest -Force }
if (-not (Get-Printer | Where-Object Name -match "dnp|rx1|ds-?rx")) {
  Write-Warning "Belum ada printer DNP di Windows. Agen tetap dipasang dan menunggu printer."
}
# pembungkus: variabel lingkungan untuk agen, log ke berkas
$run = Join-Path $dest "print-agent.cmd"
@"
@echo off
set API_BASE=$ApiBase
set CAMERA_TOKEN=$token
set SSL_CERT_FILE=$dest\ca.crt
set PRINTER_NAME=$(Read-Env "PRINTER_NAME")
"$py" -I "$dest\print-agent.py" >> "$dest\print-agent.log" 2>&1
"@ | Set-Content -Encoding ASCII $run
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$run`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit 0 -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "WE Photobooth Printer" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName "WE Photobooth Printer"
Write-Host "Agen printer terpasang (Windows). Log: $dest\print-agent.log"
