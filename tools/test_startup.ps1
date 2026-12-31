# Read-only packaged tests. Virtual sound card, no physical streams or prompt submission.
[CmdletBinding()]
param(
    [ValidateSet('all','startup','gpu','cpu')][string]$Mode = 'all'
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Exe = (Resolve-Path -LiteralPath (Join-Path $Root 'MayonakaVoice.exe')).Path
$Reports = Join-Path $Root 'reports'
$OriginalQt = $env:QT_QPA_PLATFORM
$OriginalCpu = $env:DOT_CPU
$OriginalTemp = $env:TEMP
$OriginalTmp = $env:TMP
$Sha = (Get-FileHash -LiteralPath $Exe -Algorithm SHA256).Hash
$Tests = @(
    @{ Name = 'startup'; Report = 'startup'; Source = 'startup-kokoro-3'; Voice = 'kokoro:3'; Options = '--startup' }
    @{ Name = 'gpu'; Report = 'packaged-gpu'; Source = 'selftest-kokoro-3'; Voice = 'kokoro:3'; Options = '--gui --codex --audio --languages --speaker' }
    @{ Name = 'cpu'; Report = 'packaged-cpu'; Source = 'selftest-kokoro-92'; Voice = 'kokoro:92'; Options = '--gui --speaker' }
)
try {
    $env:QT_QPA_PLATFORM = 'offscreen'
    $env:TEMP = Join-Path $Root '.work\tmp'
    $env:TMP = $env:TEMP
    New-Item -ItemType Directory -Force -Path $Reports,$env:TEMP | Out-Null
    foreach ($Test in $Tests) {
        if ($Mode -ne 'all' -and $Mode -ne $Test.Name) { continue }
        $env:DOT_CPU = if ($Test.Name -eq 'cpu') { '1' } else { '0' }
        $File = Join-Path $Reports ($Test.Source + '.json')
        if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($Root)).AvailableFreeSpace -lt 512MB) {
            throw 'Not enough free space to run the test safely.'
        }
        $Start = [DateTime]::UtcNow
        $Watch = [Diagnostics.Stopwatch]::StartNew()
        $Process = Start-Process -FilePath $Exe -WorkingDirectory $Root -WindowStyle Hidden -ArgumentList @('--check', '--adaptive-memory', '--voice', $Test.Voice, $Test.Options) -PassThru
        if (-not $Process.WaitForExit(180000)) { throw "Check did not complete. Inspect test PID $($Process.Id)." }
        $Watch.Stop()
        if (-not (Test-Path -LiteralPath $File) -or (Get-Item -LiteralPath $File).LastWriteTimeUtc -lt $Start) {
            throw "Check did not produce a new report for $($Test.Name)"
        }
        $Row = Get-Content -Raw -LiteralPath $File -Encoding UTF8 | ConvertFrom-Json
        if ($Process.ExitCode -ne 0 -or -not $Row.packaged -or -not $Row.ok -or $Row.voice -ne $Test.Voice) {
            throw "Check failed for $($Test.Name). See $File"
        }
        if ($Test.Name -eq 'cpu' -and $Row.cuda) { throw 'CPU test used the GPU' }
        if ($Row.PSObject.Properties['engine']) {
            # Runtime paths can contain a Windows account name. Keep only the backend.
            $Row.engine = if ($Row.cuda) { 'Optional CUDA runtime' } else { 'Bundled CPU runtime' }
        }
        if ($Row.audio_backend -ne 'virtual' -or $Row.portaudio_imported) { throw 'Unexpected physical audio backend' }
        if ($Test.Name -eq 'gpu' -and -not $Row.cuda -and -not $Row.memory_limited -and -not $Row.cpu_fallback) {
            throw 'CUDA unavailable without a recorded fallback'
        }
        if ((Get-FileHash -LiteralPath $Exe -Algorithm SHA256).Hash -ne $Sha) { throw 'Binary changed during checks' }
        $Row | Add-Member -NotePropertyName executable_sha256 -NotePropertyValue $Sha
        $Row | Add-Member -NotePropertyName process_ms -NotePropertyValue $Watch.ElapsedMilliseconds
        $Destination = Join-Path $Reports ($Test.Report + '.json')
        $Text = ConvertTo-Json -InputObject $Row -Depth 10
        [System.IO.File]::WriteAllText($Destination,$Text,[Text.UTF8Encoding]::new($false))
        Write-Output ("{0} ok {1}, CUDA {2}, {3} ms from process start to exit" -f $Test.Name,$Row.ok,$Row.cuda,$Watch.ElapsedMilliseconds)
    }
} finally {
    $env:DOT_CPU = $OriginalCpu
    $env:QT_QPA_PLATFORM = $OriginalQt
    $env:TEMP = $OriginalTemp
    $env:TMP = $OriginalTmp
}
