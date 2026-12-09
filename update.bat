@echo off
title Update Couch Hub
cd /d "%~dp0"
echo Downloading the latest Couch Hub from GitHub...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$zip = Join-Path $env:TEMP 'couch-hub-latest.zip'; $dir = Join-Path $env:TEMP 'couch-hub-latest';" ^
  "Invoke-WebRequest 'https://github.com/wizardthevizard/Couch-Hub/archive/refs/heads/main.zip' -OutFile $zip -UseBasicParsing;" ^
  "if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }; Expand-Archive $zip $dir;" ^
  "$src = (Get-ChildItem $dir -Directory | Select-Object -First 1).FullName;" ^
  "$keep = @('apps.json','remote_token.txt','couch_hub.log');" ^
  "Get-ChildItem $src -Recurse -File | ForEach-Object {" ^
  "  $rel = $_.FullName.Substring($src.Length + 1);" ^
  "  if ($keep -notcontains $rel) { $t = Join-Path (Get-Location) $rel; New-Item -ItemType Directory -Force -Path (Split-Path $t) | Out-Null; Copy-Item $_.FullName $t -Force }" ^
  "};" ^
  "Write-Host 'Updated. Your apps.json (app order and settings) was kept.'"
if errorlevel 1 (
  echo.
  echo The update failed. Check your internet connection and try again.
) else (
  echo.
  echo Done. Quit Couch Hub ^(Settings, Sleep ^& power, Quit Couch Hub^) and open it again.
)
pause
