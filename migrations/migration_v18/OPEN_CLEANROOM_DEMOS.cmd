@echo off
setlocal
set "CLEANROOM_DEMO_DIR=%~dp0"
set "CLEANROOM_DEMO_PYTHON=%~dp0python_env\.venv\Scripts\python.exe"
set "CLEANROOM_DEMO_PYTHONW=%~dp0python_env\.venv\Scripts\pythonw.exe"

if not exist "%CLEANROOM_DEMO_PYTHON%" set "CLEANROOM_DEMO_PYTHON=%~dp0..\..\.venv\Scripts\python.exe"
if not exist "%CLEANROOM_DEMO_PYTHONW%" set "CLEANROOM_DEMO_PYTHONW=%~dp0..\..\.venv\Scripts\pythonw.exe"

if "%~1"=="" if exist "%CLEANROOM_DEMO_PYTHONW%" goto run_windowed
if exist "%CLEANROOM_DEMO_PYTHON%" goto run_venv
where py >nul 2>nul
if errorlevel 1 goto no_python
py -3 "%CLEANROOM_DEMO_DIR%tools\cleanroom_demo_launcher.py" %*
goto done

:run_venv
"%CLEANROOM_DEMO_PYTHON%" "%CLEANROOM_DEMO_DIR%tools\cleanroom_demo_launcher.py" %*
goto done

:run_windowed
start "" "%CLEANROOM_DEMO_PYTHONW%" "%CLEANROOM_DEMO_DIR%tools\cleanroom_demo_launcher.py"
exit /b 0

:no_python
echo Could not find the repository .venv or the Windows py launcher.
echo Expected: "%CLEANROOM_DEMO_PYTHON%"
exit /b 1

:done
if errorlevel 1 pause
exit /b %errorlevel%
