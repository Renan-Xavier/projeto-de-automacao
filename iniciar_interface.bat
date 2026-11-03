@echo off
title AutoFinance AI - Interface Grafica Desktop
color 0b
echo ========================================================
echo   AutoFinance AI -- Sistema de Automacao Financeira
echo   Iniciando Interface Grafica Desktop (CustomTkinter)...
echo ========================================================
echo.

cd /d "%~dp0"

python -c "import customtkinter" >nul 2>&1
if errorlevel 1 (
    echo [AVISO] Instalando dependencias da interface grafica...
    pip install -r requirements.txt
)

echo [OK] Abrindo janela do sistema...
start pythonw main.py
if errorlevel 1 (
    python main.py
)

exit