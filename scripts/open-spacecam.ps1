param([ValidateRange(1, 65535)][int]$Port = 8765)

$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = 'SpaceCam'
$url = "http://127.0.0.1:$Port"

$openWhenReady = {
    param([string]$Url, [int]$WaitSeconds)

    $deadline = [DateTime]::UtcNow.AddSeconds($WaitSeconds)
    do {
        $api = $null
        try {
            $api = Invoke-RestMethod -Uri "$Url/openapi.json" -UseBasicParsing -TimeoutSec 2
        } catch {
            # The server can still be starting.
        }
        if ($api.info.title -eq 'SpaceCam') {
            Start-Process -FilePath $Url -ErrorAction Stop
            return $true
        }
        if ($WaitSeconds -gt 0) { Start-Sleep -Milliseconds 400 }
    } while ([DateTime]::UtcNow -lt $deadline)
    return $false
}

$browserJob = $null
try {
    if (& $openWhenReady $url 0) { return }

    $browserJob = Start-Job -ScriptBlock $openWhenReady -ArgumentList $url, 30
    & (Join-Path $PSScriptRoot 'start.ps1') -Port $Port
    if ($LASTEXITCODE) { throw "SpaceCam exited with code $LASTEXITCODE." }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    Read-Host 'Press Enter to close'
} finally {
    if ($browserJob) { Remove-Job -Job $browserJob -Force }
}
