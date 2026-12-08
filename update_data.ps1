param(
    [int]$FromYear = 2018,
    [int]$ToYear = (Get-Date).Year,
    [switch]$Refresh
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$arguments = @("fetch_data.py", "--from-year", $FromYear, "--to-year", $ToYear)
if ($Refresh) {
    $arguments += "--refresh"
}
python @arguments
