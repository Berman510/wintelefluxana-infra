# Runs only the release's install wizard (Invoke-InstallWizard), exactly as install.ps1 calls it for a new
# install: no manifest, install.ps1's parameter defaults, the tray preselected, frame capture off (PresentMon
# not on this PC). The wizard only collects answers; nothing is installed. The answers are printed at the end.
param([Parameter(Mandatory)][string]$Src)
$ErrorActionPreference = 'Stop'
$Scripts = Join-Path $Src 'scripts'
foreach ($m in 'Wtf.Common', 'Influx', 'HardwareProfile', 'Wtf.Tui', 'LocalStack', 'HWiNFO.Setup', 'Grafana', 'DashboardKit', 'Dashboards', 'FrameCapture') {
    Import-Module (Join-Path $Scripts "$m.psm1") -Force
}
. (Join-Path $Scripts 'Install-Wizard.ps1')
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $Src 'install.ps1'), [ref]$null, [ref]$null)
$cur = @{}
foreach ($p in $ast.ParamBlock.Parameters) {
    $name = $p.Name.VariablePath.UserPath
    $cur[$name] = if ($p.DefaultValue) { Invoke-Expression $p.DefaultValue.Extent.Text } else { $null }
}
$cur.FrameCapture = [switch]$false
$cur.Tray = [switch]$true
$answers = Invoke-InstallWizard -Current $cur -Manifest $null
Write-Host ''
Write-Host "HARNESS: wizard returned: $(if ($null -eq $answers) { 'cancelled' } else { ($answers.Keys | Sort-Object | ForEach-Object { "$_=$($answers[$_])" }) -join '; ' })"
