@echo off
chcp 65001 >nul
if "%~1"=="--robot" (title Cabina de retratos - ROBOT REAL) else (title Cabina de retratos - robot simulado)
cd /d "%~dp0windows\backend"
if exist .venv\instalado.txt goto listo

echo Primera vez: instalo lo necesario. Son unos cientos de MB, tarda varios minutos.
where py >nul 2>nul
if errorlevel 1 (python -m venv .venv) else (py -m venv .venv)
if errorlevel 1 goto sin_python
.venv\Scripts\python -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto sin_paquetes
echo ok> .venv\instalado.txt

:listo
if not exist .env copy .env.example .env >nul
.venv\Scripts\python download_models.py yunet u2netp face_landmarker
if errorlevel 1 echo Aviso: falto un modelo. La cabina abre, pero el retrato puede salir peor.
.venv\Scripts\python tools\iniciar_cabina.py %*
goto fin

:sin_python
echo.
echo No encontre Python. Instalalo desde python.org y vuelve a abrir este archivo.
goto fin

:sin_paquetes
echo.
echo Fallo la instalacion. Revisa tu internet y vuelve a abrir este archivo.

:fin
echo.
pause
