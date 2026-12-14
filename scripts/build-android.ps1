param([string]$OutputFile)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$tools = Join-Path $root '.tools'
$packages = New-Item -ItemType Directory -Path (Join-Path $tools 'packages') -Force
$source = Join-Path $root 'android'

function Invoke-Tool($executable, [string[]]$arguments) {
    & $executable @arguments
    if ($LASTEXITCODE) { throw "$executable exited with code $LASTEXITCODE." }
}

function Get-SdkPackage($file, $checksum, $directory, $marker) {
    $destination = Join-Path $tools $directory
    if (-not (Test-Path -LiteralPath (Join-Path $destination $marker))) {
        $archive = Join-Path $packages.FullName $file
        if (-not (Test-Path -LiteralPath $archive) -or
            (Get-FileHash -LiteralPath $archive -Algorithm SHA1).Hash -ne $checksum) {
            Invoke-Tool curl.exe @('-fsSL', '--retry', '3', '--connect-timeout', '15',
                "https://dl.google.com/android/repository/$file", '-o', $archive)
        }
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA1).Hash -ne $checksum) {
            throw "Android SDK package checksum failed for $file."
        }
        Expand-Archive -LiteralPath $archive -DestinationPath $destination -Force
    }
}

foreach ($name in 'java.exe', 'javac.exe', 'jar.exe', 'keytool.exe') {
    if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "JDK tool missing: $name." }
}
Get-SdkPackage 'build-tools_r35_windows.zip' 'af059bb67cf7786f45ee0db85e2d24985df1b4b6' 'android-build-tools-35' 'android-15\aapt2.exe'
Get-SdkPackage 'platform-35-ext15_r01.zip' 'ce757091f933b7ac646bf197ce8957cc73b95614' 'android-platform-35' 'android-35-ext15\android.jar'
$sdk = Join-Path $tools 'android-build-tools-35\android-15'
$platform = Join-Path $tools 'android-platform-35\android-35-ext15\android.jar'
$scratch = Join-Path $tools ('android-build-' + [guid]::NewGuid().ToString('N'))
$classes = New-Item -ItemType Directory -Path (Join-Path $scratch 'classes') -Force
$dex = New-Item -ItemType Directory -Path (Join-Path $scratch 'dex') -Force
$res = Join-Path $scratch 'resources.zip'
$classJar = Join-Path $scratch 'spacecam.jar'
$apk = Join-Path $scratch 'unsigned.apk'
$aligned = Join-Path $scratch 'aligned.apk'
$aapt2 = Join-Path $sdk 'aapt2.exe'
$javaSources = @(Get-ChildItem -LiteralPath (Join-Path $source 'src') -Filter '*.java' -Recurse -File |
    ForEach-Object FullName)

function Project-Relative($path) { return '.\' + $path.Substring($root.Length + 1) }
# The Windows Android build tools need relative paths for projects in non-ASCII folders.
Push-Location -LiteralPath (Join-Path $root 'frontend')
try { Invoke-Tool npm.cmd @('run','build:album') }
finally { Pop-Location }
Push-Location -LiteralPath $root
try {
    Invoke-Tool $aapt2 @('compile', '--dir', 'android\res', '-o', (Project-Relative $res))
    Invoke-Tool $aapt2 @('link', '-A', 'frontend\dist-album', '-I', (Project-Relative $platform), '--manifest', 'android\AndroidManifest.xml',
        '-o', (Project-Relative $apk), (Project-Relative $res))
} finally { Pop-Location }
$lambdaStubs = Join-Path $sdk 'core-lambda-stubs.jar'
Invoke-Tool javac.exe (@('-encoding', 'UTF-8', '-source', '8', '-target', '8', '-Xlint:-options',
    '-bootclasspath', "$platform;$lambdaStubs", '-d', $classes.FullName) + $javaSources)
Invoke-Tool jar.exe @('--create', '--file', $classJar, '-C', $classes.FullName, '.')
Invoke-Tool java.exe @('-cp', (Join-Path $sdk 'lib\d8.jar'), 'com.android.tools.r8.D8',
    '--min-api', '29', '--lib', $platform, '--output', $dex.FullName, $classJar)
Push-Location -LiteralPath $dex.FullName
try { Invoke-Tool (Join-Path $sdk 'aapt.exe') @('add', '..\unsigned.apk', 'classes.dex') }
finally { Pop-Location }
Push-Location -LiteralPath $root
try { Invoke-Tool (Join-Path $sdk 'zipalign.exe') @('-f', '4', (Project-Relative $apk), (Project-Relative $aligned)) }
finally { Pop-Location }

if (-not $OutputFile) { $OutputFile = Join-Path $root 'artifacts\SpaceCam-Album.apk' }
$OutputFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputFile)
$null = New-Item -ItemType Directory -Path (Split-Path -Parent $OutputFile) -Force
$signing = New-Item -ItemType Directory -Path (Join-Path $tools 'android-signing') -Force
$keystore = Join-Path $signing.FullName 'spacecam.p12'
$passwordFile = Join-Path $signing.FullName 'password.txt'
$signer = Join-Path $sdk 'lib\apksigner.jar'
try {
    if (Test-Path -LiteralPath $keystore) {
        $env:SPACECAM_KEYSTORE_PASSWORD = (Get-Content -LiteralPath $passwordFile -Raw).Trim()
    } else {
        $secret = New-Object byte[] 32
        $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $generator.GetBytes($secret) }
        finally { $generator.Dispose() }
        $env:SPACECAM_KEYSTORE_PASSWORD = [Convert]::ToBase64String($secret)
        Invoke-Tool keytool.exe @('-genkeypair', '-noprompt', '-keystore', $keystore, '-alias', 'spacecam',
            '-storetype', 'PKCS12', '-keyalg', 'RSA', '-keysize', '3072', '-validity', '10000',
            '-dname', 'CN=SpaceCam Local', '-storepass:env', 'SPACECAM_KEYSTORE_PASSWORD')
        Set-Content -LiteralPath $passwordFile -Value $env:SPACECAM_KEYSTORE_PASSWORD -NoNewline -Encoding ascii
    }
    Invoke-Tool java.exe @('-jar', $signer, 'sign', '--ks', $keystore, '--ks-key-alias', 'spacecam',
        '--ks-pass', 'env:SPACECAM_KEYSTORE_PASSWORD', '--out', $OutputFile, $aligned)
    Invoke-Tool java.exe @('-jar', $signer, 'verify', '--verbose', $OutputFile)
} finally {
    [Environment]::SetEnvironmentVariable('SPACECAM_KEYSTORE_PASSWORD', $null, 'Process')
}
Get-Item -LiteralPath $OutputFile
