# Run the desktop binary once per voice with a virtual sound card and no network.
[CmdletBinding()]
param(
    [ValidateRange(0,300)]
    [int]$WaitForHeadroom = 0,
    [ValidateSet('ui-summary','ui-gpu-replay','ui-pressure')]
    [string]$Report = 'ui-summary',
    [string[]]$Voices = @('kokoro:3','kokoro:92','rvc:tianyi','rvc:miku','rvc:miku_soft','rvc:teto','rvc:mambo','bvp:kobe','gsv:yuezheng_ling','melo:0')
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Exe = (Resolve-Path -LiteralPath (Join-Path $Root 'MayonakaVoice.exe')).Path
$Reports = Join-Path $Root 'reports'
$env:QT_QPA_PLATFORM = 'offscreen'
$env:TEMP = Join-Path $Root '.work\tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $Reports,$env:TEMP | Out-Null
$Results = [ordered]@{
    executable_sha256 = (Get-FileHash -LiteralPath $Exe -Algorithm SHA256).Hash
    started_utc = [DateTime]::UtcNow.ToString('o')
    wait_limit_seconds = $WaitForHeadroom
    rows = @()
}
$Probe = @'
import json, sys, time
sys.path.insert(0, sys.argv[1])
from dot.runtime import available_commit_mib, available_physical_mib
start = time.monotonic()
while True:
    physical, commit = available_physical_mib(), available_commit_mib()
    waited = time.monotonic() - start
    ready = physical >= 2950 and commit >= 7900
    if ready or waited >= float(sys.argv[2]):
        print(json.dumps(dict(wait_s=round(waited, 2), ram_mib=physical, commit_mib=commit, ready=ready)))
        break
    time.sleep(2)
'@
$Failed = $false
foreach ($Voice in $Voices) {
    if ($Voice -notmatch '^[a-z]+:[a-z0-9_]+$') { throw 'Invalid voice key' }
    $Key = $Voice.Replace(':','-')
    $File = Join-Path $Reports ("check-ui-$Key.json")
    # Let Windows reclaim resources from the previous process. The application
    # always decides its backend at runtime, even after the wait expires.
    if ($WaitForHeadroom -gt 0) {
        $Sample = & (Join-Path $Root '.venv\Scripts\python.exe') -I -c $Probe $Root $WaitForHeadroom
        if ($LASTEXITCODE -ne 0) { throw 'Pre-launch memory check failed' }
        Write-Output ("Before {0} {1}" -f $Voice,$Sample)
        $Before = $Sample | ConvertFrom-Json
    }
    if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($Root)).AvailableFreeSpace -lt 512MB) {
        throw 'Not enough free space to run the test safely.'
    }
    $Start = [DateTime]::UtcNow
    $Process = Start-Process -FilePath $Exe -WorkingDirectory $Root -WindowStyle Hidden -ArgumentList @('--check','--adaptive-memory','--exercise','--voice',$Voice) -PassThru
    $PeakWorkingSet = 0
    $PeakCommit = 0
    while (-not $Process.WaitForExit(1500)) {
        if (([DateTime]::UtcNow-$Start).TotalSeconds -gt 180) { throw "MayonakaVoice test timed out. Check test PID $($Process.Id)." }
        $Group = Get-Process -Name MayonakaVoice -ErrorAction SilentlyContinue | Where-Object {
            $_.Path -eq $Exe -and $_.StartTime.ToUniversalTime() -ge $Start
        }
        $WorkingSet = ($Group | Measure-Object -Property WorkingSet64 -Sum).Sum
        $Commit = ($Group | Measure-Object -Property PrivateMemorySize64 -Sum).Sum
        if ($Commit -gt $PeakCommit) { $PeakCommit = $Commit }
        if ($WorkingSet -gt $PeakWorkingSet) { $PeakWorkingSet = $WorkingSet }
    }
    if (-not (Test-Path -LiteralPath $File) -or (Get-Item -LiteralPath $File).LastWriteTimeUtc -lt $Start) {
        throw "Missing or stale test file for $Voice"
    }
    $Check = Get-Content -Raw -LiteralPath $File -Encoding Utf8 | ConvertFrom-Json
    if (-not $Check.packaged -or $Check.voice -ne $Voice -or $Check.audio_backend -ne 'virtual' -or $Check.portaudio_imported) {
        throw "Wrong test target or audio backend for $Voice"
    }
    $Check | Add-Member -NotePropertyName exit_code -NotePropertyValue $Process.ExitCode
    if ($WaitForHeadroom -gt 0) {
        $Check | Add-Member -NotePropertyName prelaunch -NotePropertyValue $Before
    }
    $Check | Add-Member -NotePropertyName max_sampled_working_set_mib -NotePropertyValue ([Math]::Round($PeakWorkingSet/1MB,1))
    $Check | Add-Member -NotePropertyName max_sampled_private_mib -NotePropertyValue ([Math]::Round($PeakCommit/1MB,1))
    $Results.rows += $Check
    if ($Process.ExitCode -ne 0 -or -not $Check.ok -or -not $Check.timing_pass -or $Check.output_underruns -gt 0 -or $Check.max_queue_gap_ms -gt 0) { $Failed = $true }
    Write-Output ("{0} exit {1} ok {2} local {3}ms, synth {4}ms, gap {5}ms, stop {6}ms, underruns {7} {8}" -f $Voice,$Process.ExitCode,$Check.ok,$Check.end_to_start_ms,$Check.gui_timing.generate,$Check.max_queue_gap_ms,$Check.queue_clear_ms,$Check.output_underruns,$Check.error)
    $Text = ConvertTo-Json -InputObject $Results -Depth 10
    [System.IO.File]::WriteAllText((Join-Path $Reports ($Report + '.json')),$Text,[Text.UTF8Encoding]::new($false))
    if (-not $Check.ok) { throw "Stopping after failure in $Voice. Check the report before continuing." }
}
if ((Get-FileHash -LiteralPath $Exe -Algorithm SHA256).Hash -ne $Results.executable_sha256) { throw 'Binary changed during tests' }
if ($Failed) { throw "One or more cases need review. See reports\$Report.json." }
