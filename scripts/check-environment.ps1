$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber, OSArchitecture,
    @{n='RAMGiB';e={[math]::Round($_.TotalVisibleMemorySize / 1MB, 1)}},
    @{n='FreeRAMGiB';e={[math]::Round($_.FreePhysicalMemory / 1MB, 1)}} | Format-List
Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors | Format-List
Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' |
    Select-Object DeviceID, @{n='FreeGiB';e={[math]::Round($_.FreeSpace / 1GB, 1)}} | Format-Table
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used,memory.free --format=csv
}
Get-Command py,python,uv,node,npm.cmd,ffmpeg,ffprobe,colmap,nvcc -ErrorAction SilentlyContinue |
    Select-Object Name, Source | Format-Table
if (Get-Command py -ErrorAction SilentlyContinue) { py -0p }
if (Get-Command ffmpeg -ErrorAction SilentlyContinue) { ffmpeg -version | Select-Object -First 1 }
Push-Location -LiteralPath $root
try {
    if (Test-Path -LiteralPath '.venv\Scripts\python.exe') {
        & '.venv\Scripts\python.exe' -c 'from reconstruction.tools import command, gpu_status, health; print("COLMAP:", command("colmap")); print("Reconstruction:", health(gpu_status()))'
    }
} finally {
    Pop-Location
}

