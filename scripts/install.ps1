param([switch]$WebOnly, [switch]$EngineOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function Run($exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$exe exited with code $LASTEXITCODE" }
}

Push-Location -LiteralPath $root
try {
    if ($EngineOnly) {
        $env:PATH = (Join-Path $root '.tools\bin') + ';' + $env:PATH
        $env:UV_PYTHON_BIN_DIR = Join-Path $root '.tools\bin'
    } else {
    foreach ($name in @('uv', 'npm.cmd', 'py')) {
        if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "$name is missing. See docs/环境配置.md." }
    }
    Run py @('-3.11', '--version')
    }
    New-Item -ItemType Directory -Path .tools -Force | Out-Null
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $root '.tools\python'
    $env:UV_CACHE_DIR = Join-Path $root '.tools\uv-cache'
    $env:UV_CONCURRENT_DOWNLOADS = '3'
    $env:UV_HTTP_TIMEOUT = '180'
    $env:UV_HTTP_RETRIES = '5'
    if (-not $EngineOnly) {
    if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        Run uv @('venv', '--python', '3.11', '--no-managed-python', '.venv')
    }
    Run uv @('pip', 'install', '--python', '.venv\Scripts\python.exe', '-r', 'backend\requirements.txt')
    Run npm.cmd @('--prefix', 'frontend', 'ci', '--no-audit', '--no-fund')
    Run npm.cmd @('--prefix', 'frontend', 'run', 'build')
    }
    if ($WebOnly) { return }

    if (Test-Path -LiteralPath '.tools\engine-health.json') {
        Remove-Item -LiteralPath '.tools\engine-health.json'
    }
    foreach ($name in @('nvidia-smi', 'ffmpeg', 'ffprobe')) {
        if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "$name is missing. See docs/环境配置.md." }
    }
    Run nvidia-smi @('--query-gpu=name,memory.total,memory.free', '--format=csv', '-i', '0')
    if (-not $env:SPACECAM_COLMAP -and -not (Get-ChildItem .tools -Recurse -Filter colmap.exe -File | Select-Object -First 1)) {
        $archive = Join-Path $root '.tools\colmap-3.11.1.zip'
        if (-not (Test-Path -LiteralPath $archive) -or (Get-Item -LiteralPath $archive).Length -ne 153987261) {
            Run curl.exe @('--fail', '--location', '--retry', '4', '--retry-all-errors', '--connect-timeout', '30',
                'https://github.com/colmap/colmap/releases/download/3.11.1/colmap-x64-windows-cuda.zip', '--output', "$archive.part")
            if ((Get-Item -LiteralPath "$archive.part").Length -ne 153987261) { throw 'Incomplete COLMAP archive.' }
            Move-Item -LiteralPath "$archive.part" -Destination $archive -Force
        }
        $colmapHome = Join-Path $root '.tools\colmap-3.11.1'
        New-Item -ItemType Directory -Path $colmapHome -Force | Out-Null
        Run tar.exe @('-xf', $archive, '-C', $colmapHome)
    }
    $colmapExe = $env:SPACECAM_COLMAP
    if (-not $colmapExe) {
        $colmapExe = (Get-ChildItem .tools -Directory -Filter 'colmap*' |
            ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Recurse -Filter colmap.exe -File } |
            Select-Object -First 1).FullName
    }
    if (-not $colmapExe) { throw 'COLMAP executable was not found.' }
    [string[]]$colmapHelp = & $colmapExe '-h'
    if ($LASTEXITCODE -ne 0 -or ($colmapHelp -join ' ') -notmatch 'with CUDA') {
        throw 'COLMAP CUDA binary did not pass its CLI check.'
    }
    $engine = Join-Path $root '.venv-engine\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $engine)) {
        Run uv @('python', 'install', '3.10.22')
        Run uv @('venv', '--python', '3.10.22', '--managed-python', '.venv-engine')
    }
    Run uv @('pip', 'install', '--python', $engine, '--no-build', '--index', 'https://download.pytorch.org/whl/cu124',
        '--index-strategy', 'unsafe-best-match', '-r', 'config\engine-requirements.txt')
    Run uv @('pip', 'check', '--python', $engine)

    $env:TORCH_HOME = Join-Path $root '.tools\torch-cache'
    $env:PYTHONUTF8 = '1'
    $env:CUDA_VISIBLE_DEVICES = '0'
    $env:WANDB_MODE = 'disabled'
    Run $engine @('-c', 'from torchvision.models import alexnet, AlexNet_Weights; alexnet(weights=AlexNet_Weights.DEFAULT, progress=False)')
    [string[]]$result = & $engine 'reconstruction\engine_entry.py' 'verify'
    if ($LASTEXITCODE -ne 0) { throw 'Nerfstudio / gsplat CUDA self-test failed.' }
    $result[-1] | ConvertFrom-Json | Out-Null
    [IO.File]::WriteAllText((Join-Path $root '.tools\engine-health.json'), $result[-1], [Text.UTF8Encoding]::new($false))
    Write-Host 'SpaceCam installation and CUDA self-test passed.'
} finally {
    Pop-Location
}

