param([int]$Port = 8765)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $listener) {
    Start-Process -FilePath python -ArgumentList @("-m", "http.server", $Port, "--bind", "127.0.0.1") -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
    Start-Sleep -Seconds 1
}
Start-Process "http://127.0.0.1:$Port/"
