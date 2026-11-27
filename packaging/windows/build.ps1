param([string] $Runtime)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
if (-not $Runtime) { $Runtime = Join-Path $project '.build\runtime\python' }
$Runtime = (Resolve-Path -LiteralPath $Runtime).Path
foreach ($exe in @('python.exe', 'pythonw.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Runtime $exe))) { throw "Missing $exe in $Runtime" }
}

$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$source = Join-Path $PSScriptRoot 'Setup.cs'
$work = New-Item -ItemType Directory -Force -Path (Join-Path $project '.build\windows-package')
$output = New-Item -ItemType Directory -Force -Path (Join-Path $project 'dist')
$uninstaller = Join-Path $work.FullName 'Uninstall.exe'
$zip = Join-Path $work.FullName 'payload.zip'
$setup = Join-Path $output.FullName 'BlackAddersProfiler-0.1.0-Windows-x64-Setup.exe'

& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /r:System.Windows.Forms.dll "/out:$uninstaller" $source
if ($LASTEXITCODE -ne 0) { throw 'Uninstaller compilation failed.' }
$python = Join-Path $Runtime 'python.exe'
& $python -B (Join-Path $PSScriptRoot 'payload.py') $project $Runtime $uninstaller $zip
if ($LASTEXITCODE -ne 0) { throw 'Payload packaging failed.' }

& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /define:INSTALLER `
    /r:System.Windows.Forms.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll `
    "/resource:$zip,payload.zip" "/out:$setup" $source
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
Get-Item -LiteralPath $setup
