# The DLL ships in AppRuntime/native. End users do not need a compiler.
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$target = Join-Path $project '.work\native'
New-Item -ItemType Directory -Force -Path $target | Out-Null
$env:TEMP = Join-Path $project '.work\tmp'
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
$env:TMP = $env:TEMP
$compiler = (Get-Command g++.exe -CommandType Application -ErrorAction Stop).Source
$arch = & $compiler -dumpmachine
if ($arch -notlike 'x86_64-w64-mingw32*') { throw "Use 64-bit MinGW-w64 g++ (found $arch)" }
$source = Join-Path $PSScriptRoot 'process_audio.cpp'
$out = Join-Path $target 'MayonakaAudio.dll'
& $compiler -std=c++17 -Wall -Wextra -fno-exceptions -fno-rtti -Os -s -shared -static -static-libgcc -static-libstdc++ '-Wl,--no-insert-timestamp' -o $out $source -lole32 -luuid -lmmdevapi
if ($LASTEXITCODE -ne 0) { throw 'Failed to compile Windows process-loopback support' }
Get-FileHash -LiteralPath $out -Algorithm SHA256
$speech = Join-Path $PSScriptRoot 'windows_speech.cpp'
$reader = Join-Path $target 'MayonakaSpeech.dll'
& $compiler -std=c++17 -Wall -Wextra -fno-exceptions -fno-rtti -Os -s -shared -static -static-libgcc -static-libstdc++ '-Wl,--no-insert-timestamp' -o $reader $speech -lsapi -lole32 -luuid
if ($LASTEXITCODE -ne 0) { throw 'Failed to compile the offline Windows speech fallback' }
Get-FileHash -LiteralPath $reader -Algorithm SHA256
