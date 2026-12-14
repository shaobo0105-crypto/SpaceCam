param([string]$OutputFile)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$version = '1.0.3650.58'
$sdk = Join-Path $root ".tools\webview2-sdk-$version"
$libraries = Join-Path $sdk 'lib\net462'
$winForms = Join-Path $libraries 'Microsoft.Web.WebView2.WinForms.dll'
$core = Join-Path $libraries 'Microsoft.Web.WebView2.Core.dll'
$loader = Join-Path $sdk 'runtimes\win-x64\native\WebView2Loader.dll'
if (-not (Test-Path -LiteralPath $winForms) -or -not (Test-Path -LiteralPath $loader)) {
    $packages = New-Item -ItemType Directory -Path (Join-Path $root '.tools\packages') -Force
    $package = Join-Path $packages.FullName "webview2-$version.zip"
    $url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg"
    & curl.exe -fsSL --retry 3 --connect-timeout 15 $url -o $package
    if ($LASTEXITCODE) { throw 'Download of the Microsoft WebView2 SDK failed.' }
    Expand-Archive -LiteralPath $package -DestinationPath $sdk -Force
}
if (-not $OutputFile) { $OutputFile = Join-Path $root 'SpaceCam.exe' }
$OutputFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputFile)
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$source = Join-Path $PSScriptRoot 'SpaceCamLauncher.cs'
$icon = Join-Path $root 'assets\SpaceCam.ico'
$arguments = @('/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/codepage:65001',
    '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll', '/reference:System.Net.Http.dll',
    "/reference:$core", "/reference:$winForms", "/win32icon:$icon", "/out:$OutputFile", $source)
& $compiler @arguments
if ($LASTEXITCODE) { throw "Windows build failed with code $LASTEXITCODE." }
Get-Item -LiteralPath $OutputFile
