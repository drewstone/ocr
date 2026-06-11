@echo off
REM Wrapper: run the CLI with the project venv, from any directory. (Windows)
REM No `cd`: relative paths must resolve against the caller's directory.
set "DIR=%~dp0"
if exist "%DIR%.venv\Scripts\python.exe" (
  set "PY=%DIR%.venv\Scripts\python.exe"
) else (
  set "PY=python"
)
set "PYTHONPATH=%DIR%;%PYTHONPATH%"
"%PY%" -m ocr.cli %*
