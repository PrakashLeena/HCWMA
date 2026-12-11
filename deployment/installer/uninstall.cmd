@echo off
rem HCWMA uninstaller: runs uninstall.ps1 for this one run only (the PowerShell policy is not changed).
rem It leaves the program folder first, so the folder can be moved to the Recycle Bin afterwards.
set "HERE=%~dp0"
cd /d "%TEMP%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%uninstall.ps1" %*
pause
