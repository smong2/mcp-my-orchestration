@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PY_CMD="
where python >nul 2>&1 && set "PY_CMD=python"
if not defined PY_CMD (
  where py >nul 2>&1 && set "PY_CMD=py -3"
)
if not defined PY_CMD (
  echo Python 3.9 이상이 필요합니다. Python 설치 후 다시 실행하세요.
  pause
  exit /b 1
)

if "%~1"=="" (
  %PY_CMD% scripts\init_project.py menu --background
  goto :done
)
if /I "%~1"=="-list" goto :list
if /I "%~1"=="--list" goto :list
if /I "%~1"=="list" goto :list
if /I "%~1"=="-h" goto :help
if /I "%~1"=="--help" goto :help

echo 사용법: start.bat [-list] 1>&2
exit /b 2

:list
%PY_CMD% scripts\init_project.py list
goto :done

:help
echo 사용법: start.bat [-list]
exit /b 0

:done
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" pause
exit /b %EXIT_CODE%
