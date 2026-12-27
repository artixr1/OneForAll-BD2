@echo off
setlocal
set "PYTHONPATH=%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -X utf8 -m bd2tool %*
) else (
  python -X utf8 -m bd2tool %*
)
exit /b %errorlevel%
