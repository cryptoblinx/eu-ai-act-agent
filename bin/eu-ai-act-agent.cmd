@echo off
rem Run the agent from a checkout, without installing it. Uses .venv if there is one.
setlocal
set "ROOT=%~dp0.."
set "PY=python"
if exist "%ROOT%\.venv\Scripts\python.exe" set "PY=%ROOT%\.venv\Scripts\python.exe"
set "PYTHONPATH=%ROOT%\src;%PYTHONPATH%"
"%PY%" -m eu_ai_act_agent.cli %*
