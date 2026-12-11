@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

rem Python GUI launcher: prefer bundled portable Python, then system Python.
set "PYW="
set "PY="

rem 1) Bundled portable Python
if exist "%~dp0python\pythonw.exe" set "PYW=%~dp0python\pythonw.exe"
if exist "%~dp0python\python.exe" set "PY=%~dp0python\python.exe"

rem 2) PATH search, skip WindowsApps store stubs
if not defined PYW for /f "delims=" %%i in ('where pythonw 2^>nul') do (
    if not defined PYW (
        set "CAND=%%i"
        if "!CAND:WindowsApps=!"=="!CAND!" set "PYW=%%i"
    )
)
if not defined PY for /f "delims=" %%i in ('where python 2^>nul') do (
    if not defined PY (
        set "CAND=%%i"
        if "!CAND:WindowsApps=!"=="!CAND!" set "PY=%%i"
    )
)

rem 3) py launcher
if not defined PY if exist "%SystemRoot%\py.exe" for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do if not defined PY set "PY=%%i"

rem 4) Common install locations
if not defined PY for /d %%d in ("%LocalAppData%\Programs\Python\Python3*") do if not defined PY if exist "%%d\python.exe" set "PY=%%d\python.exe"
if not defined PY for /d %%d in ("C:\Python3*") do if not defined PY if exist "%%d\python.exe" set "PY=%%d\python.exe"

if not defined PYW if defined PY set "PYW=%PY:python.exe=pythonw.exe%"
if defined PYW if not exist "%PYW%" set "PYW="

if defined PYW (
    start "" "%PYW%" "%~dp0osgb2tiles_gui.py"
    if not errorlevel 1 goto :done
    echo pythonw failed, retrying with console to show errors...
)
if defined PY (
    "%PY%" "%~dp0osgb2tiles_gui.py"
    if errorlevel 1 (
        echo.
        echo GUI exited with an error. See messages above.
        pause
    )
    goto :done
)

echo.
echo Python 3 was not found. The release package should include a python\ folder.
echo Please extract the full package again, or install Python 3.10+ and retry.
pause
:done
endlocal