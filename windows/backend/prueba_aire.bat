@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv-prueba (
  echo Preparando por primera vez, tarda un par de minutos...
  where py >nul 2>nul
  if errorlevel 1 (python -m venv .venv-prueba) else (py -m venv .venv-prueba)
  .venv-prueba\Scripts\python -m pip install -q "numpy>=1.26,<3" "opencv-contrib-python>=4.10"
)
.venv-prueba\Scripts\python tools\prueba_aire.py %*
pause
