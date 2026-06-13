<#
.SYNOPSIS
    Qwen-Harness PowerShell Execution Wrapper (run-harness.ps1)
.DESCRIPTION
    Validates the local development environment (Python 3.12, .venv, .env, API keys),
    enforces fail-closed live trading protections, and starts the orchestrator.
#>

param (
    [Parameter(Mandatory=$true, Position=0)]
    [string]$Task,

    [Parameter(Mandatory=$false)]
    [switch]$Resume
)

$ErrorActionPreference = "Stop"

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host " QWEN-HARNESS DEVELOPMENT RUNTIME ENVIRONMENT CHECKS" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan

# 1. Check Python Version (Must be Python 3.12)
try {
    $pyVersion = & python --version 2>&1
    Write-Host "[Check] Current Python command output: $pyVersion" -ForegroundColor Gray
    if ($pyVersion -notmatch "3\.12\.") {
        Write-Error "[Error] Python version must be 3.12.x. Please adjust your PATH or environment."
    }
    Write-Host "[Check] Python 3.12 check passed." -ForegroundColor Green
} catch {
    Write-Error "[Error] Python command was not found in the PATH. Python 3.12 is required."
}

# 2. Check Virtual Environment (.venv)
$VenvPath = Join-Path $PSScriptRoot ".venv"
if (-not (Test-Path $VenvPath)) {
    Write-Host "[Warning] Virtual environment (.venv) was not found at $VenvPath." -ForegroundColor Yellow
    Write-Host "Creating virtual environment..." -ForegroundColor Gray
    & python -m venv $VenvPath
}

# Activate virtual environment
$ActivateScript = Join-Path $VenvPath "Scripts\Activate.ps1"
if (Test-Path $ActivateScript) {
    Write-Host "[Venv] Activating virtual environment..." -ForegroundColor Gray
    . $ActivateScript
} else {
    Write-Error "[Error] Activation script not found at $ActivateScript."
}

$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
$RequirementsFile = Join-Path $PSScriptRoot "requirements.txt"
if (-not (Test-Path $RequirementsFile)) {
    Write-Error "[Error] requirements.txt was not found at $RequirementsFile."
}

Write-Host "[Deps] Installing pinned harness dependencies..." -ForegroundColor Gray
& $VenvPython -m pip install --disable-pip-version-check -r $RequirementsFile
if ($LASTEXITCODE -ne 0) {
    Write-Error "[Error] Harness dependency installation failed."
}
& $VenvPython -c "import pydantic, pytest, typing_extensions, tzdata"
if ($LASTEXITCODE -ne 0) {
    Write-Error "[Error] Harness dependency import check failed."
}

# 3. Check for .env file
$EnvFile = Join-Path $PSScriptRoot ".env"
$EnvExample = Join-Path $PSScriptRoot ".env.example"

if (-not (Test-Path $EnvFile)) {
    Write-Host "[Env] .env file not found. Copying from .env.example..." -ForegroundColor Yellow
    if (Test-Path $EnvExample) {
        Copy-Item -Path $EnvExample -Destination $EnvFile
        Write-Host "[Env] .env file copied. Please configure your API keys in $EnvFile." -ForegroundColor Yellow
    } else {
        Write-Error "[Error] Neither .env nor .env.example exists in the project root."
    }
}

# Load .env variables into environment block
Get-Content $EnvFile | Foreach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#")) {
        $parts = $line.Split("=", 2)
        if ($parts.Length -eq 2) {
            $key = $parts[0].Trim()
            $val = $parts[1].Trim()
            if ($key -eq "OPENROUTER_API_KEY" -or [string]::IsNullOrEmpty([Environment]::GetEnvironmentVariable($key))) {
                [Environment]::SetEnvironmentVariable($key, $val, "Process")
            }
        }
    }
}

# 4. Fail-Closed Live Trading Check
$TradingMode = [Environment]::GetEnvironmentVariable("TRADING_MODE")
if ($null -eq $TradingMode) {
    $TradingMode = "dry_run"
}
$TradingMode = $TradingMode.ToLower()

if ($TradingMode -notin @("dry_run", "paper_trading")) {
    Write-Host "[ERROR] Fail-Closed: development harness only permits dry_run or paper_trading ($TradingMode received)." -ForegroundColor Red
    Exit 1
}
Write-Host "[Check] Trading mode check passed ($TradingMode is safe for dev/test)." -ForegroundColor Green

$KisEnvironment = [Environment]::GetEnvironmentVariable("KIS_ENV")
if ($null -eq $KisEnvironment) {
    $KisEnvironment = ""
}
$KisEnvironment = $KisEnvironment.ToLower()
if ($KisEnvironment -notin @("", "virtual")) {
    Write-Host "[ERROR] Fail-Closed: dry_run/paper_trading only permit KIS_ENV=virtual or unset ($KisEnvironment received)." -ForegroundColor Red
    Exit 1
}
Write-Host "[Check] KIS environment check passed ($KisEnvironment)." -ForegroundColor Green

# 5. Check OpenRouter API Key
$ApiKey = [Environment]::GetEnvironmentVariable("OPENROUTER_API_KEY")
if ([string]::IsNullOrEmpty($ApiKey) -or $ApiKey -eq "your_openrouter_key") {
    Write-Error "[Error] OPENROUTER_API_KEY is not configured in .env. Please set it to a valid key."
}
Write-Host "[Check] API key presence verified." -ForegroundColor Green

# 6. Execute Python Orchestrator
Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host " STARTING QWEN-HARNESS ORCHESTRATOR" -ForegroundColor Cyan
if ($Resume) {
    Write-Host "Mode: RESUME state from state folder." -ForegroundColor Yellow
}
Write-Host "Task: $Task" -ForegroundColor Gray
Write-Host "======================================================================" -ForegroundColor Cyan

$cliArgs = @()
if ($Resume) {
    $cliArgs += "--resume"
}
$cliArgs += $Task

& $VenvPython (Join-Path $PSScriptRoot "qwen_orchestrator.py") $cliArgs
Exit $LASTEXITCODE
