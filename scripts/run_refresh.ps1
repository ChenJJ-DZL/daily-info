$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$LogDir = Join-Path $ProjectRoot "logs"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir | Out-Null
}
$LogFile = Join-Path $LogDir ("refresh_" + (Get-Date -Format "yyyy-MM-dd") + ".log")

"[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Starting daily news refresh..." | Out-File -FilePath $LogFile -Append -Encoding utf8
python cli.py refresh *>> $LogFile
"[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Finished with exit code $LASTEXITCODE" | Out-File -FilePath $LogFile -Append -Encoding utf8
exit $LASTEXITCODE
