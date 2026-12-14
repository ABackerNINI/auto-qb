<#
.SYNOPSIS
    Monitor every running qBittorrent instance with ProcDump and write a full
    memory dump on unhandled exception. Multi-instance safe.

.DESCRIPTION
    Background: qBittorrent 5.2.3 crashes at a fixed offset 0xab82 inside its
    own exception-unwind / stacktrace machinery. The WER record only captures
    the SECONDARY access violation, so a real minidump is needed to recover the
    original exception. See memory-bank/reports/26-12-14-1122-report-qbittorrent-crash-forensics.html

    Why this script exists:
      - "(Get-Process qbittorrent).Id" returns an ARRAY when 2+ qB instances run.
        Passing it inline expands to multiple argv tokens, ProcDump sees a bad
        argument list and prints help instead of monitoring. This script takes
        each PID explicitly, one ProcDump process per instance.
      - ProcDump must be told the exact PID; monitoring by name attaches only
        to whichever instance it resolves first.

    Dump type: -ma (full memory). Use -Mini switch for a smaller triage dump.
    Trigger:   -e  (UNHANDLED exception only). Do NOT add "-e 1": first-chance
               exceptions inside qB/libtorrent would flood the folder and alter
               crash timing.

.PARAMETER DumpFolder
    Folder to receive *.dmp files. Default: C:\QBDumps

.PARAMETER ProcDumpPath
    Path to procdump64.exe. Default: resolved from PATH, then .\procdump64.exe,
    then C:\Tools\procdump64.exe. Override if yours lives elsewhere.

.PARAMETER MaxDumps
    ProcDump -n value: number of dumps per instance before that monitor exits.
    Default: 3.

.PARAMETER Mini
    Write a mini dump (-mm) instead of full (-ma). Smaller but less context.

.PARAMETER IntervalSeconds
    Re-scan for NEW qB processes every N seconds and attach monitors to them.
    Default: 30. Set 0 to attach once to currently running instances only.

.PARAMETER AsPostmortem
    Install ProcDump as the Windows postmortem debugger instead of attaching to
    current instances. AFFECTS ALL CRASHING PROGRAMS on this machine. Must run
    elevated. Use -UninstallPostmortem to restore the previous setting.
    This is the most reliable option when qB crashes before ProcDump can attach.

.PARAMETER UninstallPostmortem
    Remove the ProcDump postmortem debugger registration (procdump64.exe -u).

.EXAMPLE
    # Elevated shell recommended. Monitor all current + future qB instances.
    .\watch-qb-crash.ps1

.EXAMPLE
    # Custom dump folder, mini dumps, rescan every 10s
    .\watch-qb-crash.ps1 -DumpFolder D:\QBDumps -Mini -IntervalSeconds 10

.EXAMPLE
    # Most reliable: install as postmortem debugger, then remove after capture
    .\watch-qb-crash.ps1 -AsPostmortem
    # ... wait for a crash, then:
    .\watch-qb-crash.ps1 -UninstallPostmortem

.NOTES
    - Run in an ELEVATED PowerShell. ProcDump needs debug privilege for -ma.
    - Accepts the Sysinternals EULA via -accepteula on first use.
    - Each ProcDump writes DUMPS per instance; keep the dump folder on a disk
      with room for several full dumps (hundreds of MB each).
    - SECURITY: a full dump (-ma) contains the entire process memory and may
      include secrets such as the qB WebAPI password. Keep $DumpFolder local,
      not on a network share or a world-readable path; this script tightens its
      ACL on creation. Do not upload dumps to public places. -AsPostmortem
      captures EVERY crashing process, so its dumps may expose other apps too.
    - To stop attaching monitors: close their windows / Stop-Process on the
      procdump64 PIDs. Postmortem mode: use -UninstallPostmortem.
#>

[CmdletBinding(DefaultParameterSetName = 'Monitor')]
param(
    [string]$DumpFolder = 'C:\QBDumps',
    [string]$ProcDumpPath,
    [ValidateRange(1, 100)]
    [int]$MaxDumps = 3,
    [switch]$Mini,
    [int]$IntervalSeconds = 30,
    [Parameter(ParameterSetName = 'Install')]
    [switch]$AsPostmortem,
    [Parameter(ParameterSetName = 'Uninstall')]
    [switch]$UninstallPostmortem
)

$ErrorActionPreference = 'Stop'

function Resolve-ProcDump {
    param([string]$ExplicitPath)

    if ($ExplicitPath) {
        if (-not (Test-Path -LiteralPath $ExplicitPath -PathType Leaf)) {
            throw "ProcDump not found at explicit path: $ExplicitPath"
        }
        return (Resolve-Path -LiteralPath $ExplicitPath).Path
    }

    $cmd = Get-Command procdump64.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    $candidates = @(
        (Join-Path (Get-Location).Path 'procdump64.exe'),
        'C:\Tools\procdump64.exe',
        'C:\Sysinternals\procdump64.exe'
    )
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath $c -PathType Leaf) { return $c }
    }

    throw 'procdump64.exe not found. Pass -ProcDumpPath <full path> or put it on PATH.'
}

function Test-IsElevated {
    $id = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object System.Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
}

$pd = Resolve-ProcDump -ExplicitPath $ProcDumpPath
Write-Host "ProcDump: $pd"

if ($UninstallPostmortem) {
    Write-Host 'Removing ProcDump postmortem debugger registration...'
    & $pd -u
    Write-Host "Exit code: $LASTEXITCODE"
    exit $LASTEXITCODE
}

if (-not (Test-IsElevated)) {
    Write-Warning 'Not running elevated. Full dumps (-ma) will likely fail. Right-click PowerShell -> Run as Administrator.'
}

if (-not (Test-Path -LiteralPath $DumpFolder -PathType Container)) {
    New-Item -ItemType Directory -Path $DumpFolder -Force | Out-Null
    Write-Host "Created dump folder: $DumpFolder"
}

# Full memory dumps may contain sensitive data (e.g. qB WebAPI password stored
# in process memory). Restrict the folder to the current user + administrators,
# removing inherited ACEs so other local logins cannot read the dumps.
try {
    $acl = icacls $DumpFolder
    if ($acl -match 'BUILTIN\\Users|\(I\)') {
        # Numeric SIDs must be prefixed with '*' for icacls grantee, including
        # the current user SID. Native icacls failure does NOT honor
        # $ErrorActionPreference='Stop', so check $LASTEXITCODE explicitly.
        $userSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        icacls $DumpFolder /inheritance:r /grant:r '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F' "*${userSid}:(OI)(CI)F" | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "Restricted dump folder ACL to administrators, SYSTEM, and current user."
        } else {
            Write-Warning "icacls exited with $LASTEXITCODE; dump folder ACL was NOT tightened. Set it manually."
        }
    }
} catch {
    Write-Warning "Could not tighten dump folder ACL; please set it manually: $($_.Exception.Message)"
}

$dumpSwitch = if ($Mini) { '-mm' } else { '-ma' }

if ($AsPostmortem) {
    Write-Host 'Installing ProcDump as postmortem debugger for ALL crashing programs...'
    Write-Host "  dump type: $dumpSwitch  folder: $DumpFolder"
    & $pd -accepteula -i $dumpSwitch $DumpFolder
    Write-Host "Exit code: $LASTEXITCODE"
    Write-Host 'Done. After a crash, remove with: .\watch-qb-crash.ps1 -UninstallPostmortem'
    exit $LASTEXITCODE
}

# Monitor mode: attach one ProcDump per PID. Track which PIDs we have attached.
$attached = @{}
$dumpFlag = if ($Mini) { 'mini' } else { 'full' }

Write-Host "Mode: attach-per-PID ($dumpFlag dumps), -n $MaxDumps, rescan every $IntervalSeconds s"
Write-Host 'Trigger: unhandled exception only (-e). Press Ctrl+C to stop this watcher.'
Write-Host 'NOTE: each ProcDump child keeps running after this watcher exits; close their windows to stop them.'

function Attach-Instance {
    param([int]$PidToWatch)

    if ($attached.ContainsKey($PidToWatch)) { return }
    $proc = Get-Process -Id $PidToWatch -ErrorAction SilentlyContinue
    if (-not $proc) { return }
    if ($proc.ProcessName -notmatch '^qbittorrent') { return }

    # One ProcDump process per explicit PID. NEVER pass an array of IDs inline:
    # "(Get-Process qbittorrent).Id" with 2+ instances expands to multiple argv
    # tokens and ProcDump prints help instead of monitoring (observed 2026-12-14).
    try {
        Start-Process -FilePath $pd -ArgumentList @(
            '-accepteula',
            $dumpSwitch,
            '-e',
            '-n', "$MaxDumps",
            "$PidToWatch",
            "`"$DumpFolder`""
        ) -PassThru | ForEach-Object {
            $attached[$PidToWatch] = $_.Id
            $start = if ($proc.StartTime) { $proc.StartTime.ToString('yyyy-MM-dd HH:mm:ss') } else { 'unknown' }
            Write-Host ("[{0}] attached procdump PID {1} -> qB PID {2} (started {3})" -f `
                (Get-Date -Format 'HH:mm:ss'), $_.Id, $PidToWatch, $start)
        }
    }
    catch {
        Write-Warning ("[{0}] failed to attach qB PID {1}: {2}" -f (Get-Date -Format 'HH:mm:ss'), $PidToWatch, $_.Exception.Message)
    }
}

# Initial scan of all running qB instances.
$procs = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'qbittorrent%'" -ErrorAction SilentlyContinue)
if ($procs.Count -eq 0) {
    Write-Host 'No qB instance currently running.'
}
foreach ($p in $procs) {
    Write-Host ("  found qB PID {0}  parent {1}  cmd: {2}" -f $p.ProcessId, $p.ParentProcessId, $p.CommandLine)
    Attach-Instance -PidToWatch $p.ProcessId
}

if ($IntervalSeconds -le 0) {
    Write-Host 'One-shot attach complete (-IntervalSeconds 0).'
    exit 0
}

try {
    while ($true) {
        Start-Sleep -Seconds $IntervalSeconds

        # Prune entries whose ProcDump child has exited (it exits after -n dumps).
        $dead = @($attached.Keys | Where-Object {
            $ppid = $attached[$_]
            -not (Get-Process -Id $ppid -ErrorAction SilentlyContinue)
        })
        foreach ($k in $dead) {
            Write-Host ("[{0}] procdump for qB PID {1} exited; will re-attach if qB still runs" -f (Get-Date -Format 'HH:mm:ss'), $k)
            $attached.Remove($k)
        }

        $current = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'qbittorrent%'" -ErrorAction SilentlyContinue)
        foreach ($p in $current) {
            Attach-Instance -PidToWatch $p.ProcessId
        }
    }
}
catch [System.Management.Automation.PipelineStoppedException] {
    Write-Host 'Watcher stopped by user.'
}
