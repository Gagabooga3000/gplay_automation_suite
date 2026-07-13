@echo off
chcp 65001 >nul
cd /d "%~dp0"

title Google Play Automation Suite

set "PYTHON_EXE="
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=%CD%\.venv\Scripts\python.exe"

if not defined PYTHON_EXE (
    python -c "import sys; print(sys.executable)" >nul 2>&1
    if not errorlevel 1 set "PYTHON_EXE=python"
)

if not defined PYTHON_EXE (
    for /f "usebackq delims=" %%P in (`py -3 -c "import sys; print(sys.executable)" 2^>nul`) do (
        if exist "%%~fP" set "PYTHON_EXE=%%~fP"
    )
)

if not defined PYTHON_EXE (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python*") do (
        if exist "%%~fD\python.exe" set "PYTHON_EXE=%%~fD\python.exe"
    )
)

if not defined PYTHON_EXE (
    echo Python не найден. Установите Python с https://www.python.org/downloads/
    echo При установке отметьте "Add Python to PATH".
    pause
    exit /b 1
)

"%PYTHON_EXE%" -c "import requests, bs4" >nul 2>&1
if errorlevel 1 (
    echo Устанавливаю Python-зависимости...
    "%PYTHON_EXE%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Не удалось установить Python-зависимости.
        pause
        exit /b 1
    )
)

set "NPM_CMD="
for /f "delims=" %%I in ('where npm.cmd 2^>nul') do (
    if not defined NPM_CMD set "NPM_CMD=%%~fI"
)
if not defined NPM_CMD if exist "%ProgramFiles%\nodejs\npm.cmd" set "NPM_CMD=%ProgramFiles%\nodejs\npm.cmd"
if exist "%ProgramFiles%\nodejs\node.exe" set "PATH=%ProgramFiles%\nodejs;%PATH%"

if defined NPM_CMD (
    if not exist "node_modules\playwright\package.json" (
        echo Устанавливаю Node.js-зависимости...
        call "%NPM_CMD%" install --no-audit --no-fund
        if errorlevel 1 (
            echo Не удалось установить Node.js-зависимости. Checker запустится, но автоматизация будет недоступна.
        )
    )
) else (
    echo Внимание: Node.js не найден. Checker запустится, но автоматизация будет недоступна.
)

if /i "%~1"=="--check" (
    echo Проверяю Python-приложение...
    "%PYTHON_EXE%" -c "import app; print('Python UI: OK')"
    if errorlevel 1 exit /b 1
    if defined NPM_CMD (
        echo Проверяю Node.js-модули...
        call "%NPM_CMD%" run syntax
        if errorlevel 1 exit /b 1
    )
    echo Самопроверка завершена успешно.
    exit /b 0
)

"%PYTHON_EXE%" app.py
if errorlevel 1 (
    echo.
    echo Приложение завершилось с ошибкой.
    pause
)
