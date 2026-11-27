param([string] $Runtime, [string] $VJoyDirectory)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
if (-not $Runtime) { $Runtime = Join-Path $project '.build\runtime\python' }
if (-not $VJoyDirectory) { $VJoyDirectory = Join-Path $project '.build\vjoy' }
$vJoyInstaller = Join-Path $VJoyDirectory 'vJoySetup.exe'
$vJoyLicense = Join-Path $VJoyDirectory 'LICENSE.txt'
# BrunnerInnovation/vJoy release v2.2.2.0 and its tagged MIT license.
$vJoyHash = 'EF569A3105CD301B89580F18F60C66B339E95296ACF2C0DFCAF4B4BBF8AB68FE'
$licenseHash = '7F0ED151CAAB68BBFD1A37727C8FE75C94BE45AFF98A88D63BC7E46E3FB0C5E1'
$signer = 'B241959234A20431DDD887074F2884539593C1D7'
if (-not (Test-Path -LiteralPath $vJoyInstaller -PathType Leaf) -or -not (Test-Path -LiteralPath $vJoyLicense -PathType Leaf)) {
    throw "Stage the official vJoy 2.2.2.0 vJoySetup.exe and its tagged LICENSE.txt in $VJoyDirectory."
}
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $vJoyInstaller).Hash -ne $vJoyHash -or
    (Get-FileHash -Algorithm SHA256 -LiteralPath $vJoyLicense).Hash -ne $licenseHash) {
    throw 'The vJoy installer or license does not match the pinned upstream file.'
}
$signature = Get-AuthenticodeSignature -LiteralPath $vJoyInstaller
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $signer) {
    throw 'The vJoy installer is missing a valid Brunner Elektronik AG Authenticode signature.'
}
$Runtime = (Resolve-Path -LiteralPath $Runtime).Path
foreach ($exe in @('python.exe', 'pythonw.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Runtime $exe))) { throw "Missing $exe in $Runtime" }
}
$python = Join-Path $Runtime 'python.exe'
$versionModule = Join-Path $project 'black_adders\__init__.py'
$version = & $python -I -B -c "import runpy, sys; print(runpy.run_path(sys.argv[1])['VERSION'])" $versionModule
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Cannot read the numeric application version.' }

$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$source = Join-Path $PSScriptRoot 'Setup.cs'
$icon = Join-Path $project 'black_adders\assets\black-adders-profiler.ico'
$work = New-Item -ItemType Directory -Force -Path (Join-Path $project '.build\windows-package')
$output = New-Item -ItemType Directory -Force -Path (Join-Path $project 'dist')
$uninstaller = Join-Path $work.FullName 'Uninstall.exe'
$launcher = Join-Path $work.FullName 'Black Adders Profiler.exe'
$zip = Join-Path $work.FullName 'payload.zip'
$setup = Join-Path $output.FullName "BlackAddersProfiler-${version}-Windows-x64-Setup.exe"
$versionSource = Join-Path $work.FullName 'Version.cs'
@"
using System.Reflection;
[assembly: AssemblyVersion("${version}.0")]
[assembly: AssemblyFileVersion("${version}.0")]
[assembly: AssemblyInformationalVersion("$version")]
internal static class BundledVJoy
{
    internal const string Sha256 = "$vJoyHash";
    internal const string Signer = "$signer";
}
"@ | Set-Content -Encoding ASCII -LiteralPath $versionSource

& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /r:System.Windows.Forms.dll "/win32icon:$icon" "/out:$uninstaller" $source $versionSource
if ($LASTEXITCODE -ne 0) { throw 'Uninstaller compilation failed.' }
& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /r:System.Windows.Forms.dll "/win32icon:$icon" "/out:$launcher" (Join-Path $PSScriptRoot 'Launcher.cs') $versionSource
if ($LASTEXITCODE -ne 0) { throw 'Launcher compilation failed.' }
& $python -B (Join-Path $PSScriptRoot 'payload.py') $project $Runtime $uninstaller $launcher $vJoyLicense $zip
if ($LASTEXITCODE -ne 0) { throw 'Payload packaging failed.' }

& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /define:INSTALLER `
    /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll `
    "/win32icon:$icon" "/resource:$zip,payload.zip" "/resource:$vJoyInstaller,vJoySetup.exe" "/out:$setup" $source $versionSource
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
Get-Item -LiteralPath $setup
