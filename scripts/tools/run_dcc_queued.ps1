[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$JobFile,
    [int]$QueueTimeoutSeconds = 3600
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$job = Get-Content -LiteralPath $JobFile -Raw | ConvertFrom-Json
$reportRoot = Join-Path $job.cwd 'artifacts\reports\dcc_queue'
New-Item -ItemType Directory -Path $reportRoot -Force | Out-Null
$ticket = [guid]::NewGuid().ToString('N')
$recordPath = Join-Path $reportRoot ($ticket + '.json')
$record = [ordered]@{ticket=$ticket; label=$job.label; owner_pid=$PID; state='waiting'; queued_utc=[DateTimeOffset]::UtcNow.ToString('o'); job_file=(Resolve-Path -LiteralPath $JobFile).Path}
function Save-Record { [IO.File]::WriteAllText($recordPath, ($record | ConvertTo-Json -Depth 8)) }
Save-Record
$mutex = [Threading.Mutex]::new($false, 'Local\AoE3DccPipeline')
$held = $false
$deadline = [DateTime]::UtcNow.AddSeconds($QueueTimeoutSeconds)
try {
    while (-not $held) {
        if ([DateTime]::UtcNow -gt $deadline) { throw 'DCC queue timeout; no existing process was interrupted.' }
        try { $held = $mutex.WaitOne(1000) } catch [Threading.AbandonedMutexException] { $held = $true }
        if (-not $held) { continue }
        $busy = @(Get-Process -Name blender,3dsmax -ErrorAction SilentlyContinue)
        if ($busy.Count -gt 0) {
            Write-Output ('QUEUE_WAIT ' + (($busy | ForEach-Object { $_.ProcessName + ':' + $_.Id }) -join ','))
            $mutex.ReleaseMutex(); $held=$false
            Start-Sleep -Seconds 5
            continue
        }
        # Give a just-starting external job time to become visible.
        Start-Sleep -Seconds 3
        $busy = @(Get-Process -Name blender,3dsmax -ErrorAction SilentlyContinue)
        if ($busy.Count -gt 0) { $mutex.ReleaseMutex(); $held=$false }
    }
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $job.program
    $info.WorkingDirectory = $job.cwd
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    if ($info.PSObject.Properties['ArgumentList']) {
        foreach ($arg in $job.arguments) { $info.ArgumentList.Add([string]$arg) }
    } else {
        $info.Arguments = (($job.arguments | ForEach-Object {
            $arg = [string]$_
            if ($arg.Contains('"')) { throw 'Arguments containing quotes require PowerShell 7.' }
            '"' + $arg + '"'
        }) -join ' ')
    }
    $proc = [Diagnostics.Process]::new()
    $proc.StartInfo = $info
    [void]$proc.Start()
    $stdout = $proc.StandardOutput.ReadToEndAsync()
    $stderr = $proc.StandardError.ReadToEndAsync()
    $record.state='running'; $record.child_pid=$proc.Id; $record.started_utc=[DateTimeOffset]::UtcNow.ToString('o'); Save-Record
    Write-Output "QUEUE_START $($job.label) pid=$($proc.Id)"
    $ticks=0
    while (-not $proc.WaitForExit(1000)) {
        $ticks++
        if ($ticks % 30 -eq 0) { Write-Output "QUEUE_RUNNING $($job.label) elapsed=$($ticks)s" }
    }
    $outText=$stdout.GetAwaiter().GetResult()
    $errText=$stderr.GetAwaiter().GetResult()
    [IO.File]::WriteAllText($job.log, $outText + "`n" + $errText)
    $record.state='completed'; $record.exit_code=$proc.ExitCode; $record.finished_utc=[DateTimeOffset]::UtcNow.ToString('o'); Save-Record
    Write-Output $outText
    if ($errText) { Write-Output $errText }
    if ($proc.ExitCode -ne 0) { throw "DCC job failed ($($proc.ExitCode)); see $($job.log)" }
} catch {
    $record.state='failed'; $record.error=$_.Exception.Message; Save-Record
    throw
} finally {
    if ($held) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
