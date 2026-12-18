# Survival100 local watchdog. No exchange API keys; paper account only.
# The watchdog never deletes/recreates the ledger or installs Python automatically.
[CmdletBinding()]
param([ValidateSet('Install','Check','Pause','Resume','Status','SelfTest')][string]$Mode='Status')
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$workerName = 'PrePump-Survival100-Paper'
$watchName = 'PrePump-Survival100-Watchdog'
$python = Join-Path $root '.venv\Scripts\python.exe'
$worker = Join-Path $root 'paper_worker.py'
$db = Join-Path $root 'data\paper_survival\account.sqlite3'
if ($env:PAPER_DB) {
    $db = $env:PAPER_DB
    if (-not [IO.Path]::IsPathRooted($db)) { $db = Join-Path $root $db }
}
$dir = Split-Path -Parent $db
$snapshot = Join-Path $dir 'latest.json'
if ($env:PAPER_SNAPSHOT) {
    $snapshot = $env:PAPER_SNAPSHOT
    if (-not [IO.Path]::IsPathRooted($snapshot)) { $snapshot = Join-Path $root $snapshot }
}
$pauseFile = Join-Path $dir 'watchdog-paused.flag'
$statusFile = Join-Path $dir 'watchdog-status.json'
$logFile = Join-Path $dir 'watchdog.log'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$epoch = { [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() }

function Decide([bool]$paused,[bool]$hasDb,[bool]$hasRuntime,[string]$taskState,[long]$heartbeatAge,[long]$taskAge,[int]$staleChecks,[int]$attempts,[long]$sinceLast) {
    if ($paused) { return 'PAUSED' }
    if (-not $hasDb) { return 'MISSING_DB' }
    if (-not $hasRuntime) { return 'MISSING_RUNTIME' }
    if ($taskState -eq 'Disabled') { return 'TASK_DISABLED' }
    if ($taskState -eq 'Mismatch') { return 'TASK_MISMATCH' }
    if ($heartbeatAge -lt -60) { return 'CLOCK_ERROR' }
    if ($heartbeatAge -ge -60 -and $heartbeatAge -le 180) { return 'HEALTHY' }
    if ($taskState -eq 'Running' -and $taskAge -ge 0 -and $taskAge -lt 240) { return 'WARMUP' }
    if ($staleChecks -lt 2) { return 'STALE_CONFIRM' }
    if ($attempts -ge 3 -or $sinceLast -lt 300) { return 'BACKOFF' }
    if ($taskState -eq 'Running') { return 'RESTART' }
    if ($taskState -in @('Ready','Missing')) { return 'START' }
    return 'TASK_NOT_READY'
}

function Test-Policy {
    $cases = @(
        @($true,$true,$true,'Running',999,999,2,0,999,'PAUSED'),
        @($false,$false,$true,'Ready',999,999,2,0,999,'MISSING_DB'),
        @($false,$true,$false,'Ready',999,999,2,0,999,'MISSING_RUNTIME'),
        @($false,$true,$true,'Mismatch',999,999,2,0,999,'TASK_MISMATCH'),
        @($false,$true,$true,'Disabled',999,999,2,0,999,'TASK_DISABLED'),
        @($false,$true,$true,'Ready',30,999,0,0,999,'HEALTHY'),
        @($false,$true,$true,'Running',-120,999,2,0,999,'CLOCK_ERROR'),
        @($false,$true,$true,'Running',999,30,2,0,999,'WARMUP'),
        @($false,$true,$true,'Running',181,500,1,0,999,'STALE_CONFIRM'),
        @($false,$true,$true,'Running',300,500,2,0,999,'RESTART'),
        @($false,$true,$true,'Ready',300,500,2,0,999,'START'),
        @($false,$true,$true,'Missing',300,500,2,0,999,'START'),
        @($false,$true,$true,'Ready',300,500,2,3,999,'BACKOFF'),
        @($false,$true,$true,'Ready',300,500,2,1,100,'BACKOFF')
    )
    foreach ($c in $cases) {
        $actual = Decide $c[0] $c[1] $c[2] $c[3] $c[4] $c[5] $c[6] $c[7] $c[8]
        if ($actual -ne $c[9]) { throw "Watchdog self-test failed: expected $($c[9]), got $actual" }
    }
    Write-Host "WATCHDOG POLICY OK ($($cases.Count) checks)"
}
function Read-State {
    if (Test-Path -LiteralPath $statusFile -PathType Leaf) {
        try { return Get-Content -LiteralPath $statusFile -Raw -Encoding UTF8 | ConvertFrom-Json }
        catch { }
    }
    return [pscustomobject]@{ attempts=@(); stale_checks=0; status='NEW' }
}
function Save-State($state) {
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) {
        New-Item -Path $dir -ItemType Directory -Force | Out-Null
    }
    $temp = "$statusFile.$PID.tmp"
    try {
        $state | ConvertTo-Json -Depth 4 -Compress | Set-Content -LiteralPath $temp -Encoding UTF8
        Move-Item -LiteralPath $temp -Destination $statusFile -Force
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
    }
}
function Log([string]$message) {
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -Path $dir -ItemType Directory -Force | Out-Null }
    if ((Test-Path -LiteralPath $logFile) -and (Get-Item -LiteralPath $logFile).Length -gt 262144) {
        Move-Item -LiteralPath $logFile -Destination "$logFile.previous" -Force
    }
    Add-Content -LiteralPath $logFile -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $message" -Encoding UTF8
}
function Get-WorkerTask {
    return Get-ScheduledTask -TaskName $workerName -TaskPath '\' -ErrorAction SilentlyContinue
}
function Correct-Task($task) {
    if (-not $task -or @($task.Actions).Count -ne 1) { return $false }
    try {
        $a = $task.Actions[0]
        return ([IO.Path]::GetFullPath([string]$a.Execute) -ieq [IO.Path]::GetFullPath($python)) -and
            (([string]$a.Arguments).Trim() -ieq ('"' + $worker + '"')) -and
            ([IO.Path]::GetFullPath([string]$a.WorkingDirectory) -ieq [IO.Path]::GetFullPath($root))
    } catch { return $false }
}
function Register-Worker {
    if (-not (Test-Path -LiteralPath $db -PathType Leaf)) { throw 'Ledger missing: not creating a new account.' }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf) -or -not (Test-Path -LiteralPath $worker -PathType Leaf)) { throw 'Worker runtime missing.' }
    $existing = Get-WorkerTask
    if ($existing) {
        if (-not (Correct-Task $existing)) { throw 'Worker task points elsewhere; not overwriting.' }
        return
    }
    $action = New-ScheduledTaskAction -Execute $python -Argument ('"'+$worker+'"') -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $workerName -TaskPath '\' -Action $action -Trigger $trigger -Settings $settings -Principal $principal | Out-Null
}
function Read-HeartbeatAge([long]$now) {
    # A read during an atomic replacement must not be treated as a confirmed failure.
    if (-not (Test-Path -LiteralPath $snapshot -PathType Leaf)) { return [long]999999 }
    try {
        $s = Get-Content -LiteralPath $snapshot -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($s.model -eq 'survival-v1' -and [long]$s.ts -gt 0 -and [long]$s.account.heartbeat -eq [long]$s.ts) {
            return [long]($now - [long]$s.ts)
        }
    } catch { }
    # Return initial uncertainty only if file is being actively rewritten.
    $age = [long]([DateTime]::UtcNow - (Get-Item -LiteralPath $snapshot).LastWriteTimeUtc).TotalSeconds
    if ($age -ge 0 -and $age -le 180) { return [long]-999999 }
    return [long]999999
}
function Inspect-Worker {
    $now = & $epoch
    $previous = Read-State
    $attempts = @($previous.attempts | Where-Object { $_ -and $now -ge [long]$_ -and $now - [long]$_ -lt 1800 })
    $last = if ($attempts.Count) { [long]($attempts | Measure-Object -Maximum).Maximum } else { 0 }
    $lastAge = if ($last) { $now-$last } else { 999999 }
    $task = Get-WorkerTask
    $taskState = if (-not $task) { 'Missing' } elseif (-not (Correct-Task $task)) { 'Mismatch' } else { [string]$task.State }
    $taskAge = [long]999999
    if ($task -and $taskState -ne 'Mismatch') {
        $info = Get-ScheduledTaskInfo -TaskName $workerName -TaskPath '\' -ErrorAction SilentlyContinue
        if ($info) { $taskAge = [long]((Get-Date) - $info.LastRunTime).TotalSeconds }
    }
    $hasDb = Test-Path -LiteralPath $db -PathType Leaf
    $runtime = (Test-Path -LiteralPath $python -PathType Leaf) -and (Test-Path -LiteralPath $worker -PathType Leaf)
    $paused = Test-Path -LiteralPath $pauseFile
    $age = Read-HeartbeatAge $now
    $stale = if ($age -gt 180) { [int]$previous.stale_checks + 1 } else { 0 }
    $decision = Decide $paused $hasDb $runtime $taskState $age $taskAge $stale $attempts.Count $lastAge
    if ($age -eq -999999 -and $decision -eq 'CLOCK_ERROR') { $decision = 'SNAPSHOT_UNCERTAIN' }
    # Preserve restart budget even when only a single heartbeat is briefly healthy.
    if ($decision -eq 'HEALTHY') { $stale = 0 }
    $state = [ordered]@{ checked_at=$now; status=$decision; task_state=$taskState; heartbeat_age=if ($age -eq 999999 -or $age -eq -999999) {$null} else {$age}; stale_checks=$stale; attempts=@($attempts); message='' }
    if ($decision -in @('RESTART','START')) {
        # Record attempts BEFORE touching Task Scheduler; failures cannot retry in a tight loop.
        $state['attempts'] = @($attempts) + @($now)
        $state['message'] = 'Attempting recovery of the exact registered paper worker.'
        Save-State $state
        try {
            if ($taskState -eq 'Missing') { Register-Worker }
            $task = Get-WorkerTask
            if (-not (Correct-Task $task)) { throw 'Worker task changed; recovery aborted.' }
            if ((Test-Path -LiteralPath $pauseFile) -or -not (Test-Path -LiteralPath $db -PathType Leaf)) { throw 'Paused or ledger missing; recovery aborted.' }
            if ($task.State -eq 'Running') {
                # Stop only our verified scheduled task; never kill arbitrary Python processes.
                Stop-ScheduledTask -TaskName $workerName -TaskPath '\'
                for ($i=0; $i -lt 15; $i++) {
                    Start-Sleep -Seconds 1
                    $task = Get-WorkerTask
                    if (-not $task -or $task.State -ne 'Running') { break }
                }
                if (-not (Correct-Task $task) -or $task.State -eq 'Running') { throw 'Worker did not stop; no duplicate start.' }
            }
            if ((Test-Path -LiteralPath $pauseFile) -or -not (Test-Path -LiteralPath $db -PathType Leaf)) { throw 'Paused or ledger missing; recovery aborted.' }
            Start-ScheduledTask -TaskName $workerName -TaskPath '\'
            $state['status']='START_REQUESTED'
            $state['message']='Start requested; waiting for fresh worker heartbeat.'
        } catch {
            $state['status']='RECOVERY_FAILED'
            $state['message']=$_.Exception.Message
        }
    }
    Save-State $state
    if ($previous.status -ne $state.status -or $state.status -in @('START_REQUESTED','RECOVERY_FAILED')) { Log "$($state.status) task=$taskState heartbeatAge=$age $($state.message)" }
    if ($Mode -ne 'Check') { $state | ConvertTo-Json -Depth 4 }
}
function Register-Watchdog {
    Test-Policy
    if (-not (Test-Path -LiteralPath $db -PathType Leaf)) { throw 'Old account DB not found; restore or verify it before activation.' }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf) -or -not (Test-Path -LiteralPath $worker -PathType Leaf)) { throw 'Python or worker missing; run portable setup.' }
    Register-Worker
    $ps = Join-Path $PSHOME 'powershell.exe'
    $taskArgs = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -Mode Check'
    $existingWatch = Get-ScheduledTask -TaskName $watchName -TaskPath '\' -ErrorAction SilentlyContinue
    if ($existingWatch -and (@($existingWatch.Actions).Count -ne 1 -or [string]$existingWatch.Actions[0].WorkingDirectory -ine $root)) {
        throw 'Existing watchdog points elsewhere; not overwriting another installation.'
    }
    $action = New-ScheduledTaskAction -Execute $ps -Argument $taskArgs -WorkingDirectory $root
    # No repetition duration => indefinite repetition, per Task Scheduler schema.
    $periodic = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
    $login = New-ScheduledTaskTrigger -AtLogOn -User $user
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName $watchName -TaskPath '\' -Action $action -Trigger @($periodic,$login) -Settings $settings -Principal $principal -Force | Out-Null
    Write-Host "WATCHDOG INSTALLED. Checks every minute while Windows user is logged on."
    Start-ScheduledTask -TaskName $watchName -TaskPath '\'
}

if ($Mode -eq 'SelfTest') { Test-Policy; exit }
if ($Mode -eq 'Install') { Register-Watchdog; exit }
if ($Mode -eq 'Pause') {
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    Set-Content -LiteralPath $pauseFile -Value (& $epoch) -Encoding UTF8
    Write-Host 'WATCHDOG PAUSED. You may stop the worker for maintenance. Resume after updating.'
    exit
}
if ($Mode -eq 'Resume') {
    if (Test-Path -LiteralPath $pauseFile) { Remove-Item -LiteralPath $pauseFile -Force }
    Write-Host 'WATCHDOG RESUMED.'
    Start-ScheduledTask -TaskName $watchName -TaskPath '\'
    exit
}
if ($Mode -eq 'Status') {
    Get-ScheduledTask -TaskName $workerName,$watchName -TaskPath '\' -ErrorAction SilentlyContinue | Select-Object TaskName,State | Format-Table -AutoSize
    if (Test-Path -LiteralPath $pauseFile) { Write-Host 'WATCHDOG PAUSED (maintenance flag exists).' }
    if (Test-Path -LiteralPath $statusFile) { Get-Content -LiteralPath $statusFile -Raw -Encoding UTF8 }
    else { Write-Host 'Waiting for first watchdog check.' }
    exit
}
# Mutex prevents a manual check and scheduled check from overlapping.
$mutex = [System.Threading.Mutex]::new($false, 'Local\PrePumpSurvival100Watchdog')
$held = $false
try {
    try { $held = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $held = $true }
    if ($held) { Inspect-Worker }
} catch {
    try { Log "CHECK_FAILED $($_.Exception.Message)" } catch { }
    exit 1
} finally {
    if ($held) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
