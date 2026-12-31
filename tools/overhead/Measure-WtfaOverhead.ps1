<#
.SYNOPSIS
Measures the CPU, memory and I/O of WTFA's processes. Read-only: it reads Windows' process counters and changes nothing.
.DESCRIPTION
Every sample reads one snapshot of all processes (Win32_PerfRawData_PerfProc_Process), which works without administrator
rights, also for services. CPU is the processor time used between two samples, divided by the time between them and by the
number of logical processors, so 100% is the whole PC. A process is identified by its id and its start time, so a restart
or a reused id never mixes two processes. Several instances of one component are added up per sample.
Groups: 'wtfa' (Telegraf, sensor collector, tray), 'stack' (InfluxDB, Grafana), 'sensors' (HWiNFO, separate software) and 'capture'
(PresentMon: runs only during a benchmark with frame capture, or because another program started it).
The sum of a group is taken per sample, then summarized: medians of parts do not add up, and are never added.
.PARAMETER Minutes
How long to measure. .PARAMETER IntervalSeconds Time between samples.
.PARAMETER StoragePath
Optional folders (for example a local InfluxDB data folder) whose size is read at the start and the end.
.PARAMETER Condition
What the PC was doing. It is copied into the report; the script cannot check it.
.EXAMPLE
.\Measure-WtfaOverhead.ps1 -Minutes 60 -OutDir .\results -Condition 'Desktop in use, no game'
#>
[CmdletBinding()]
param(
    [ValidateRange(0.1, 1440)][double]$Minutes = 60,
    [ValidateRange(1, 300)][int]$IntervalSeconds = 10,
    [Parameter(Mandatory)][string]$OutDir,
    [string]$Condition = 'Not described',
    [string[]]$StoragePath = @()
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

# Process name (without .exe, regular expression) -> component and group
$Components = @(
    @{ Match = '^telegraf$'; Name = 'Telegraf'; Group = 'wtfa' }
    @{ Match = '^Wtf\.Collector$'; Name = 'Sensor collector'; Group = 'wtfa' }
    @{ Match = '^hwinfo-telegraf-plugin$'; Name = 'Sensor plugin of 1.x'; Group = 'wtfa' }
    @{ Match = '^wintelefluxana$'; Name = 'Tray and windows'; Group = 'wtfa' }
    @{ Match = '^influxd3?$|^influxdb3?'; Name = 'InfluxDB'; Group = 'stack' }
    @{ Match = '^grafana'; Name = 'Grafana'; Group = 'stack' }
    @{ Match = '^PresentMon'; Name = 'PresentMon (any copy)'; Group = 'capture' }
    @{ Match = '^HWiNFO(32|64)?$'; Name = 'HWiNFO'; Group = 'sensors' }
    @{ Match = '^LibreHardwareMonitor$'; Name = 'LibreHardwareMonitor (its own app)'; Group = 'sensors' }
)
function Get-Component([string]$Name) {
    $base = $Name -replace '#\d+$', ''
    foreach ($c in $Components) { if ($base -match $c.Match) { return $c } }
}
function Read-Snapshot {
    $rows = @(Get-CimInstance -ClassName Win32_PerfRawData_PerfProc_Process -Property Name, IDProcess, PercentProcessorTime, ElapsedTime,
        WorkingSet, WorkingSetPrivate, PrivateBytes, IOReadBytesPersec, IOWriteBytesPersec, Timestamp_Sys100NS -Verbose:$false)
    foreach ($r in $rows) {
        $c = Get-Component $r.Name
        if ($c) { [pscustomobject]@{ Key = "$($r.IDProcess)-$($r.ElapsedTime)"; Component = $c.Name; Group = $c.Group; Raw = $r } }
    }
}
function Get-Stat([double[]]$Values) {
    if ($null -eq $Values -or $Values.Count -eq 0) { return $null }
    $s = @($Values | Sort-Object); $n = $s.Count
    $median = if ($n % 2) { $s[($n - 1) / 2] } else { ($s[$n / 2 - 1] + $s[$n / 2]) / 2 }
    [ordered]@{ median = [math]::Round($median, 4); average = [math]::Round(($s | Measure-Object -Average).Average, 4)
        p95 = [math]::Round($s[[math]::Ceiling(0.95 * $n) - 1], 4); max = [math]::Round($s[$n - 1], 4) }
}
function Get-FolderSize([string]$Path) {
    # Nothing instead of a number when any part cannot be read: a partial size would look like a result
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) { return $null }
    $problems = @(); $size = [long]0
    foreach ($f in @(Get-ChildItem -LiteralPath $Path -Recurse -File -Force -ErrorAction SilentlyContinue -ErrorVariable problems)) { $size += $f.Length }
    if ($problems.Count) { return $null }
    $size
}

$logical = [Environment]::ProcessorCount
$os = Get-CimInstance Win32_OperatingSystem; $cpu = @(Get-CimInstance Win32_Processor)[0]
$gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name })
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$storageStart = @{}; foreach ($p in $StoragePath) { $storageStart[$p] = Get-FolderSize $p }

$samples = New-Object System.Collections.Generic.List[object]
$started = Get-Date; $watch = [Diagnostics.Stopwatch]::StartNew(); $end = $Minutes * 60
$previous = @{}; foreach ($p in Read-Snapshot) { $previous[$p.Key] = $p }
$seen = @{}; foreach ($p in $previous.Values) { $seen[$p.Key] = $p.Component }
$next = $IntervalSeconds; $skipped = 0; $last = 0.0
while ($next -le $end) {
    $wait = $next - $watch.Elapsed.TotalSeconds
    if ($wait -gt 0) { Start-Sleep -Milliseconds ([int]($wait * 1000)) }
    $current = @{}; $totals = @{}; $now = $watch.Elapsed.TotalSeconds; $second = [math]::Round($now, 1)
    foreach ($p in Read-Snapshot) {
        $current[$p.Key] = $p; $seen[$p.Key] = $p.Component
        if (-not $totals.ContainsKey($p.Component)) { $totals[$p.Component] = @{ Group = $p.Group; Cpu = 0.0; Ws = 0.0; Pws = 0.0; Pb = 0.0; Rd = 0.0; Wr = 0.0; New = 0 } }
        $t = $totals[$p.Component]
        $t.Ws += $p.Raw.WorkingSet; $t.Pws += $p.Raw.WorkingSetPrivate; $t.Pb += $p.Raw.PrivateBytes
        if ($previous.ContainsKey($p.Key)) {
            $q = $previous[$p.Key].Raw; $ticks = [double]($p.Raw.Timestamp_Sys100NS - $q.Timestamp_Sys100NS)
            if ($ticks -gt 0) {
                $t.Cpu += 100 * ($p.Raw.PercentProcessorTime - $q.PercentProcessorTime) / $ticks / $logical
                $t.Rd += ($p.Raw.IOReadBytesPersec - $q.IOReadBytesPersec) / ($ticks / 1e7)
                $t.Wr += ($p.Raw.IOWriteBytesPersec - $q.IOWriteBytesPersec) / ($ticks / 1e7)
            }
        } else { $t.New++ }   # started since the last sample: memory counts now, CPU and I/O from the next one
    }
    # The time between two samples was far too long (sleep, a stalled PC): its averages describe nothing, so it is left out
    $late = $now - $last -gt 2 * $IntervalSeconds; $last = $now
    if ($late) { $skipped++; $totals.Clear() }
    foreach ($name in $totals.Keys) {
        $t = $totals[$name]
        $samples.Add([pscustomobject]@{ second = $second; component = $name; group = $t.Group
                cpu_pct = [math]::Round($t.Cpu, 5); working_set_mb = [math]::Round($t.Ws / 1MB, 2); private_working_set_mb = [math]::Round($t.Pws / 1MB, 2)
                private_bytes_mb = [math]::Round($t.Pb / 1MB, 2); io_read_kbps = [math]::Round($t.Rd / 1KB, 3); io_write_kbps = [math]::Round($t.Wr / 1KB, 3); started = $t.New })
    }
    $previous = $current
    $next += $IntervalSeconds
    # After a sleep or a long stall, go on from now instead of catching up with a burst of samples
    if ($next -lt $watch.Elapsed.TotalSeconds) { $next = $watch.Elapsed.TotalSeconds + $IntervalSeconds }
}

$metrics = 'cpu_pct', 'working_set_mb', 'private_working_set_mb', 'private_bytes_mb', 'io_read_kbps', 'io_write_kbps'
$summary = @()
foreach ($g in ($samples | Group-Object component)) {
    $row = [ordered]@{ name = $g.Name; group = $g.Group[0].group; samples = $g.Count; instances_seen = @($seen.Values | Where-Object { $_ -eq $g.Name }).Count }
    foreach ($m in $metrics) { $row[$m] = Get-Stat @($g.Group | ForEach-Object { [double]$_.$m }) }
    $summary += [pscustomobject]$row
}
$groups = @()
foreach ($g in ($samples | Group-Object group)) {
    $bySecond = @($g.Group | Group-Object second)
    $row = [ordered]@{ name = $g.Name; components = @($g.Group | ForEach-Object { $_.component } | Sort-Object -Unique) }
    foreach ($m in $metrics) { $row[$m] = Get-Stat @($bySecond | ForEach-Object { [double]($_.Group | Measure-Object -Property $m -Sum).Sum }) }
    $groups += [pscustomobject]$row
}
$versions = [ordered]@{}
foreach ($p in Get-Process) {
    $c = Get-Component $p.ProcessName
    if ($c -and -not $versions.Contains($p.ProcessName)) { $v = try { $p.MainModule.FileVersionInfo.ProductVersion } catch { $null }; $versions[$p.ProcessName] = if ($v) { ($v -split '\+')[0] } else { 'not readable without administrator rights' } }
}
$result = [ordered]@{
    schema = 1; started = $started.ToString('yyyy-MM-ddTHH:mm:sszzz'); minutes = [math]::Round($watch.Elapsed.TotalMinutes, 1); interval_s = $IntervalSeconds; skipped_samples = $skipped
    condition = $Condition; logical_processors = $logical
    system = [ordered]@{ cpu = $cpu.Name.Trim(); gpus = $gpus; memory_gb = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1); windows = "$($os.Caption) $($os.Version)" }
    versions = $versions; components = $summary; groups = $groups
    not_running = @($Components | ForEach-Object { $_.Name } | Select-Object -Unique | Where-Object { $_ -notin @($summary | ForEach-Object { $_.name }) })
    storage = @($StoragePath | ForEach-Object { $after = Get-FolderSize $_; $before = $storageStart[$_]
                [ordered]@{ folder = Split-Path $_ -Leaf; growth_mb = if ($null -eq $after -or $null -eq $before) { $null } else { [math]::Round(($after - $before) / 1MB, 2) } } })
    notes = @('CPU: 100% is all logical processors.', 'I/O counts everything a process reads and writes, also over the network and pipes, not only the disk.',
        'Working sets share memory between processes, so their sum is an upper bound; private working set and private bytes are not shared.', 'Programs that start and end between two samples (nvidia-smi and small scripts that Telegraf runs) are not counted.', 'Frame rates are not measured.')
}
$stamp = $started.ToString('yyyyMMdd-HHmmss'); $base = Join-Path $OutDir "overhead-$stamp"
$utf8 = New-Object Text.UTF8Encoding $false
[IO.File]::WriteAllText([IO.Path]::GetFullPath("$base.json"), ($result | ConvertTo-Json -Depth 8), $utf8)
[IO.File]::WriteAllLines([IO.Path]::GetFullPath("$base.csv"), [string[]]@($samples | ConvertTo-Csv | Where-Object { $_ -notlike '#TYPE*' }), $utf8)
$md = @("# WTFA overhead, $($started.ToString('d MMMM yyyy HH:mm'))", '', "$($result.minutes) minutes, a sample every $IntervalSeconds s. Condition: $Condition.", "$($result.system.cpu), $logical logical processors, $($result.system.memory_gb) GB, $($result.system.windows).", '',
    '| Part | CPU median | CPU average | CPU p95 | Private working set (median) | Working set (median) | Writes (average) |', '|---|---|---|---|---|---|---|')
foreach ($r in @($summary) + @($groups | ForEach-Object { $c = $_.PSObject.Copy(); $c.name = "**All of group '$($_.name)'**"; $c })) {
    $md += "| $($r.name) | $($r.cpu_pct.median)% | $($r.cpu_pct.average)% | $($r.cpu_pct.p95)% | $([math]::Round($r.private_working_set_mb.median)) MB | $([math]::Round($r.working_set_mb.median)) MB | $([math]::Round($r.io_write_kbps.average, 1)) KB/s |"
}
$md += ''; $md += "Not running during the measurement: $($result.not_running -join ', ')."; if ($skipped) { $md += "$skipped sample(s) left out: the PC slept or stalled." }
foreach ($x in $result.storage) { $md += "Growth of $($x.folder): $(if ($null -eq $x.growth_mb) { 'not readable' } else { "$($x.growth_mb) MB" })." }
$md += ''; $md += $result.notes | ForEach-Object { "- $_" }
[IO.File]::WriteAllText([IO.Path]::GetFullPath("$base.md"), ($md -join "`n") + "`n", $utf8)
Write-Output "$base.json"
