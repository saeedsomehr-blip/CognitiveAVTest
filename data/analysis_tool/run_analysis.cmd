@echo off
setlocal
cd /d "%~dp0"
set "PYTHON_CMD=python"
%PYTHON_CMD% -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1
if errorlevel 1 (
    set "PYTHON_CMD=py -3"
)
%PYTHON_CMD% -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1
if errorlevel 1 (
    echo Python 3.10 or newer is required. Install Python and try again.
    pause
    exit /b 1
)
%PYTHON_CMD% -c "import openpyxl" >nul 2>&1
if errorlevel 1 (
    echo Installing the Excel export dependency: openpyxl
    %PYTHON_CMD% -m pip install "openpyxl>=3.1,<4"
    if errorlevel 1 (
        echo Could not install openpyxl. Check your Python installation and connection.
        pause
        exit /b 1
    )
)
if not "%~1"=="" (
    %PYTHON_CMD% analyze.py %*
    if errorlevel 1 exit /b 1
    exit /b 0
)
echo CognitiveAVTest - Current Task Analysis
echo.
echo 1. Choose participants and create HTML + Excel
echo 2. Create HTML + Excel for all participants
echo 3. Create Excel only for all participants
echo 4. Exit
echo.
set /p choice=Choose an option [1-4]:
if "%choice%"=="1" (
    %PYTHON_CMD% analyze.py
) else if "%choice%"=="2" (
    %PYTHON_CMD% analyze.py --all
) else if "%choice%"=="3" (
    %PYTHON_CMD% analyze.py --all --excel-only
) else if "%choice%"=="4" (
    exit /b 0
) else (
    echo Invalid choice.
    pause
    exit /b 1
)
if errorlevel 1 (
    echo Analysis could not be completed.
    pause
    exit /b 1
)
echo.
echo Analysis completed. Reports are in data\analysis_tool\reports.
pause
exit /b 0
