# Starts the Mira Agent server (if it isn't running yet) and opens the app in Brave.
# Used by the "Mira Agent" desktop shortcut. The server runs in its own minimised window
# titled "Mira Agent server": close that window to stop it.

$ErrorActionPreference = "Stop"
$root    = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$python  = Join-Path $backend ".venv\Scripts\python.exe"
$url     = "http://localhost:8000/"
# The health check uses 127.0.0.1: Windows PowerShell tries IPv6 for "localhost" first and only
# falls back after about 2 seconds, longer than the check waits.
$health  = "http://127.0.0.1:8000/"
$brave   = @(
  "$env:ProgramFiles\BraveSoftware\Brave-Browser\Application\brave.exe",
  "${env:ProgramFiles(x86)}\BraveSoftware\Brave-Browser\Application\brave.exe",
  "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\Application\brave.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

function Test-Server {
  try { (Invoke-WebRequest -Uri $health -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 } catch { $false }
}

function Show-Error([string]$message) {
  Add-Type -AssemblyName PresentationFramework
  [System.Windows.MessageBox]::Show($message, "Mira Agent", "OK", "Error") | Out-Null
}

if (-not (Test-Server)) {
  if (-not (Test-Path $python)) { Show-Error "Can't find the backend's Python at`n$python`n`nSet up the backend first (see the README)."; exit 1 }
  # Real evaluations through the Claude CLI, unless MODEL_PROVIDER says otherwise (for example llamacpp).
  $provider = if ($env:MODEL_PROVIDER -match '^[\w.-]+$') { $env:MODEL_PROVIDER } else { 'claude_cli' }
  $cmd = "title Mira Agent server && set WORKER_ENABLED=true&& set MODEL_PROVIDER=$provider&& `"$python`" -m uvicorn app.main:app --app-dir `"$backend`" --port 8000"
  Start-Process -FilePath "cmd.exe" -ArgumentList "/k", $cmd -WorkingDirectory $backend -WindowStyle Minimized
  $deadline = (Get-Date).AddSeconds(60)
  while (-not (Test-Server)) {
    if ((Get-Date) -gt $deadline) { Show-Error "The server didn't start within a minute. Open the 'Mira Agent server' window on the taskbar to see why."; exit 1 }
    Start-Sleep -Milliseconds 500
  }
}

$config = Invoke-RestMethod -Uri ($health + "api/auth/config") -TimeoutSec 5
if ($config.provider -notin @("claude_cli", "claude-cli", "anthropic")) {
  Show-Error "Port 8000 is running $($config.provider). Stop that server and restart Mira with Claude before evaluating."
  exit 1
}

if ($brave) { Start-Process -FilePath $brave -ArgumentList $url }
else { Start-Process $url }  # Brave isn't installed: fall back to the default browser
