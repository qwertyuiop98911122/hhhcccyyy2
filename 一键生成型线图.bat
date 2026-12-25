@echo off
setlocal
cd /d "%~dp0"
set "APP="
for %%E in ("%~dp0*.exe") do set "APP=%%~fE"
if defined APP (
    "%APP%" --cli "%~dp0models\g23_bulk_01.stl" -o "%~dp0out_gui" --lpp 80.0 --b 13.2 --depth 6.0 --draft 4.86 --cb 0.7619
) else (
    python "%~dp0hull2lines_app.py" --cli "%~dp0models\g23_bulk_01.stl" -o "%~dp0out_gui" --lpp 80.0 --b 13.2 --depth 6.0 --draft 4.86 --cb 0.7619
)
if errorlevel 1 (
    echo Generation failed.
    pause
    exit /b 1
)
start "" "%~dp0out_gui"
