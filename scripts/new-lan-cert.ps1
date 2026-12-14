param([Parameter(Mandatory)][ipaddress]$LanIP)
$ErrorActionPreference = 'Stop'
if ($LanIP.AddressFamily -ne 'InterNetwork') { throw 'Use the Wi-Fi IPv4 address shown by start.ps1.' }
$root = Split-Path -Parent $PSScriptRoot
$openssl = (Get-Command openssl -ErrorAction SilentlyContinue).Source
if (-not $openssl) {
    $git = (Get-Command git.exe -ErrorAction Stop).Source
    $openssl = Join-Path (Split-Path -Parent (Split-Path -Parent $git)) 'usr\bin\openssl.exe'
}
if (-not (Test-Path -LiteralPath $openssl)) { throw 'OpenSSL is missing. Git for Windows includes it.' }

function Run([string[]]$arguments) {
    & $openssl @arguments
    if ($LASTEXITCODE -ne 0) { throw 'OpenSSL failed.' }
}

$certs = Join-Path $root 'certs'
New-Item -ItemType Directory -Path $certs -Force | Out-Null
Push-Location -LiteralPath $certs
try {
    if (-not (Test-Path -LiteralPath 'spacecam-ca.pem')) {
        if (Test-Path -LiteralPath 'spacecam-ca-key.pem') { throw 'The CA key exists without its certificate.' }
        Run @('req', '-x509', '-newkey', 'rsa:3072', '-nodes', '-sha256', '-days', '3650',
            '-subj', '/CN=SpaceCam Local CA', '-addext', 'basicConstraints=critical,CA:TRUE',
            '-addext', 'keyUsage=critical,keyCertSign,cRLSign',
            '-keyout', 'spacecam-ca-key.pem', '-out', 'spacecam-ca.pem')
    }
    Run @('x509', '-in', 'spacecam-ca.pem', '-outform', 'DER', '-out', 'spacecam-ca.cer')
    $ext = "basicConstraints = CA:FALSE`nkeyUsage = digitalSignature,keyEncipherment`nextendedKeyUsage = serverAuth`nsubjectAltName = DNS:localhost,IP:127.0.0.1,IP:$LanIP"
    Set-Content -LiteralPath 'server-extensions.cnf' -Value $ext -Encoding ascii
    Run @('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-subj', "/CN=$LanIP",
        '-keyout', 'server-key.pem', '-out', 'server.csr')
    Run @('x509', '-req', '-in', 'server.csr', '-CA', 'spacecam-ca.pem', '-CAkey',
        'spacecam-ca-key.pem', '-CAcreateserial', '-days', '365', '-sha256',
        '-extfile', 'server-extensions.cnf', '-out', 'server.pem')
    Run @('verify', '-CAfile', 'spacecam-ca.pem', '-verify_ip', "$LanIP", 'server.pem')
    Write-Host "Android CA certificate: $(Join-Path $certs 'spacecam-ca.cer')"
} finally {
    Pop-Location
}

