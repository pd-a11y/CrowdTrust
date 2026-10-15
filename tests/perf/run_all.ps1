<#
.SYNOPSIS
  Runs the whole QTrust timing baseline: environment record, post check, the main
  scenarios (cold, warm, vote), the table-size sweep and the report. About one hour.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tests\perf\run_all.ps1
  powershell -ExecutionPolicy Bypass -File tests\perf\run_all.ps1 -Repeats 1 -SweepSizes 191
#>
param(
    [string]$Python = "E:\venvs\qtrust312\Scripts\python.exe",
    [int]$Repeats = 3,
    [int[]]$SweepSizes = @(10, 100, 191, 300, 400),
    [int]$SweepPosts = 2,
    [int]$SweepRepeats = 2
)

$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"          # QTrust prints tweet text; keep log files in UTF-8
$env:PYTHONUNBUFFERED = "1"
$Perf = $PSScriptRoot
$Root = (Resolve-Path (Join-Path $Perf "..\..")).Path
Set-Location $Root
$Session = Join-Path $Perf ("results\" + (Get-Date -Format "yyyyMMdd-HHmmss"))
New-Item -ItemType Directory -Force (Join-Path $Session "raw") | Out-Null

function Invoke-Py([string[]]$PyArgs) {
    & $Python -B @PyArgs
    if ($LASTEXITCODE -ne 0) { throw "Step failed: python $($PyArgs -join ' ')" }
}

function Start-QTrust([string]$Tag) {
    $out = Join-Path $Session "raw\server-$Tag.log"
    $err = Join-Path $Session "raw\server-$Tag.err.log"
    $arguments = @("-B", "`"$Perf\qtrust_server.py`"", "--session", "`"$Session`"")
    $process = Start-Process -FilePath $Python -ArgumentList $arguments -PassThru -NoNewWindow `
        -RedirectStandardOutput $out -RedirectStandardError $err
    $deadline = (Get-Date).AddMinutes(10)
    while ((Get-Date) -lt $deadline) {
        if ($process.HasExited) {
            Get-Content $err -Tail 15
            throw "The QTrust server stopped while starting. Full log: $err"
        }
        try {
            Invoke-RestMethod "http://127.0.0.1:5000/__bench/health" -TimeoutSec 5 | Out-Null
            return $process
        } catch {
            Start-Sleep -Seconds 3
        }
    }
    Stop-Process -Id $process.Id -Force
    throw "The QTrust server was not ready after 10 minutes. Log: $err"
}

function Stop-QTrust($process) {
    if ($process -and -not $process.HasExited) {
        Stop-Process -Id $process.Id -Force
        $process.WaitForExit()
    }
}

Write-Host "1/6 Recording the environment"
Invoke-Py @("$Perf\env_report.py", "--session", $Session)

Write-Host "2/6 Checking which posts X's oEmbed endpoint serves"
Invoke-Py @("$Perf\run_timing.py", "--check-posts", "--session", $Session)

Write-Host "3/6 Seeding the test database with 191 tweets (production size)"
Invoke-Py @("$Perf\seed_db.py", "--tweets", "191")

Write-Host "4/6 Main scenarios: cold, warm and vote, $Repeats repeats"
$server = Start-QTrust "main"
try {
    Invoke-Py @("$Perf\run_timing.py", "--session", $Session, "--repeats", "$Repeats", "--label", "main")
} finally {
    Stop-QTrust $server
}

Write-Host "5/6 Table-size sweep: $($SweepSizes -join ', ') stored tweets"
foreach ($size in $SweepSizes) {
    Invoke-Py @("$Perf\seed_db.py", "--tweets", "$size")
    $server = Start-QTrust "db$size"
    try {
        Invoke-Py @("$Perf\run_timing.py", "--session", $Session, "--scenarios", "cold",
            "--repeats", "$SweepRepeats", "--limit-posts", "$SweepPosts", "--label", "db$size")
    } finally {
        Stop-QTrust $server
    }
}
Invoke-Py @("$Perf\seed_db.py", "--tweets", "191")

Write-Host "6/6 Writing the report"
Invoke-Py @("$Perf\report.py", "--session", $Session)
Write-Host "Done. Open $Session\summary.md"
