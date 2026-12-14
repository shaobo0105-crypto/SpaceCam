param(
    [ValidateRange(1, 65535)][int]$Port = 8765,
    [string]$Bind = '0.0.0.0',
    [switch]$Https,
    [string]$CertFile,
    [string]$KeyFile,
    [string]$LogDirectory
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath '.runtime\python.exe') {
        $python = Join-Path $root '.runtime\python.exe'
        $env:PATH = (Join-Path $root '.tools\bin') + ';' + $env:PATH
    }
    if (-not (Test-Path -LiteralPath $python) -or -not (Test-Path -LiteralPath 'frontend\dist\index.html')) {
        throw 'Run scripts/install.ps1 first.'
    }
    $env:PYTHONUTF8 = '1'
    $env:PYTHONUNBUFFERED = '1'
    $server = @('-m', 'uvicorn', 'backend.main:app', '--host', $Bind, '--port', "$Port")
    $scheme = 'http'
    if ($Https -or $CertFile -or $KeyFile) {
        if (-not $CertFile) { $CertFile = Join-Path $root 'certs\server.pem' }
        if (-not $KeyFile) { $KeyFile = Join-Path $root 'certs\server-key.pem' }
        $server += @('--ssl-certfile', (Resolve-Path -LiteralPath $CertFile).Path,
                     '--ssl-keyfile', (Resolve-Path -LiteralPath $KeyFile).Path)
        $scheme = 'https'
    }
    if ($Bind -eq '0.0.0.0') {
        Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred |
            Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' } |
            ForEach-Object { Write-Host ("{0}  {1}://{2}:{3}" -f $_.InterfaceAlias, $scheme, $_.IPAddress, $Port) }
    }
    Write-Host ("SpaceCam  {0}://{1}:{2}" -f $scheme, $(if ($Bind -eq '0.0.0.0') { '127.0.0.1' } else { $Bind }), $Port)
    if ($LogDirectory) {
        $null = New-Item -ItemType Directory -Path $LogDirectory -Force
        $process = Start-Process -FilePath $python `
            -ArgumentList ($server | ForEach-Object { '"' + $_ + '"' }) -WorkingDirectory $root `
            -RedirectStandardOutput (Join-Path $LogDirectory 'server.log') `
            -RedirectStandardError (Join-Path $LogDirectory 'server-error.log') -WindowStyle Hidden -PassThru
        $process.WaitForExit()
        exit $process.ExitCode
    }
    & $python @server
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

