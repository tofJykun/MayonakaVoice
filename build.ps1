$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYINSTALLER_CONFIG_DIR = Join-Path $PSScriptRoot '.work\pyinstaller'
$env:TEMP = Join-Path $PSScriptRoot '.work\tmp'
$env:TMP = $env:TEMP
$env:PYTHONUTF8 = '1'
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($PSScriptRoot)).AvailableFreeSpace -lt 1GB) {
    throw 'Free at least 1 GiB on the build drive before building. No application files were changed.'
}
& .\native\build.ps1
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --workpath .work\build --distpath .work\dist --log-level WARN MayonakaVoice.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
& .\.venv\Scripts\python.exe .\tools\deploy_desktop.py
if ($LASTEXITCODE -ne 0) { throw 'Desktop installation failed. Review the build log.' }
Get-FileHash -LiteralPath .\MayonakaVoice.exe -Algorithm SHA256
