@echo off
chcp 65001 >nul
title Ejemplos hechos por la IA
cd /d "%~dp0windows\backend"
if not exist .venv\Scripts\python.exe (
  echo Abre primero iniciar_cabina.bat para que se instale lo necesario.
  pause
  exit /b 1
)
.venv\Scripts\python tools\generar_ejemplos.py
echo.
pause
