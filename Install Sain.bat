@echo off
setlocal
title Installing Sain
echo.
echo   ================================
echo      Installing Sain, please wait
echo   ================================
echo.
set "SRC=%~dp0"
set "APP=%LOCALAPPDATA%\Sain"

rem ---- 1. find Python 3.11 - 3.13 (install 3.12 if missing) ----
set "PY="
for %%v in (3.12 3.11 3.13) do (
  if not defined PY (
    py -%%v -c "import tkinter" >nul 2>nul && set "PY=py -%%v"
  )
)
if not defined PY (
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
)
if not defined PY (
  echo Python is not installed. Installing it now, this can take a few minutes...
  winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
)
if not defined PY (
  echo.
  echo I couldn't install Python automatically.
  echo Please install Python 3.12 from https://www.python.org/downloads/
  echo then double-click "Install Sain.bat" again.
  pause
  exit /b 1
)
echo Using Python: %PY%

rem ---- 2. copy Sain to its home folder (your data folder is kept) ----
if not exist "%APP%" mkdir "%APP%"
robocopy "%SRC%." "%APP%" /E /XD data .venv .git __pycache__ /NFL /NDL /NJH /NJS /NP >nul
if not exist "%APP%\data" mkdir "%APP%\data"

rem ---- 3. install the parts Sain needs ----
if not exist "%APP%\.venv\Scripts\python.exe" %PY% -m venv "%APP%\.venv"
"%APP%\.venv\Scripts\python.exe" -m pip install --upgrade pip -q
"%APP%\.venv\Scripts\python.exe" -m pip install -r "%APP%\requirements.txt"
if errorlevel 1 (
  echo.
  echo Something went wrong while installing. Take a screenshot of this window and send it to Claude.
  pause
  exit /b 1
)

rem ---- 4. shortcuts on the Desktop and in the Start menu ----
"%APP%\.venv\Scripts\python.exe" "%APP%\make_shortcut.py"

echo.
echo   Done! Sain is on your Desktop. Opening it now...
echo.
start "" "%APP%\.venv\Scripts\pythonw.exe" "%APP%\launcher.py"
timeout /t 5 >nul
