@echo off
setlocal
if exist "%~dp0global-traffic-monitor-cpp.exe" (
    "%~dp0global-traffic-monitor-cpp.exe" run --autostart
) else if exist "%~dp0.venv\Scripts\pythonw.exe" (
    "%~dp0.venv\Scripts\pythonw.exe" -m gtm run --autostart
) else if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -m gtm run --autostart
) else (
    uv run --project "%~dp0." global-traffic-monitor run --autostart
)
endlocal
