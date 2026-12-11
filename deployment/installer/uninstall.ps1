<#
HCWMA uninstaller (Part C).

Run it:   deployment\installer\uninstall.cmd     (-DryRun only says what would happen)

  1. quit HCWMA from its tray icon first (the uninstaller does not close it for you)
  2. removes the desktop and Start-menu shortcuts and turns off "Start with Windows"
  3. asks before touching your data in %LOCALAPPDATA%\HCWMA (default: leave it); a yes moves
     it to the Recycle Bin
  4. asks before moving the HCWMA program folder to the Recycle Bin (a short while after this
     window closes; nothing is deleted for good)
Passwords and keys in the Windows Credential Manager are not touched.
#>
[CmdletBinding()]
param([switch]$DryRun)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

function Ask([string]$Question) {
    $answer = Read-Host "$Question [y/N]"
    return $answer -match '^(y|yes)$'
}

Write-Host "HCWMA uninstaller  (program folder: $Repo)"
if ($DryRun) { Write-Host "DRY RUN: nothing will be changed." -ForegroundColor Yellow }
Write-Host "Quit HCWMA from its tray icon before going on."
if (-not (Test-Path $VenvPython)) {
    Write-Host "The HCWMA Python environment (.venv) is missing, so shortcuts and data are not touched." -ForegroundColor Yellow
} else {
    Push-Location $Repo
    try {
        if ($DryRun) { & $VenvPython -m deployment.installer.uninstall --dry-run --remove-data no }
        else { & $VenvPython -m deployment.installer.uninstall --remove-data ask }
    } finally { Pop-Location }
}

if ($DryRun) { Write-Host "(dry run) would ask to move $Repo to the Recycle Bin"; exit 0 }
if (Ask "Move the HCWMA program folder ($Repo) to the Recycle Bin?") {
    $quoted = $Repo.Replace("'", "''")
    $command = "Start-Sleep -Seconds 3; Add-Type -AssemblyName Microsoft.VisualBasic; " +
        "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('$quoted', " +
        "'OnlyErrorDialogs', 'SendToRecycleBin')"
    Start-Process powershell -WorkingDirectory $env:TEMP -WindowStyle Hidden `
        -ArgumentList "-NoProfile", "-Command", $command
    Write-Host "The program folder will move to the Recycle Bin in a few seconds." -ForegroundColor Green
} else {
    Write-Host "The program folder was left where it is."
}
