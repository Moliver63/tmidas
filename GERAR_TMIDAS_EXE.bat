@echo off
:: GERAR_TMIDAS_EXE.bat
:: Gera TMIDAS.exe — coloque este .bat na mesma pasta que todos os .py

cd /d "%~dp0"
title TMIDAS PRO — Gerando .exe

echo.
echo ============================================================
echo   TMIDAS PRO — Gerando executavel completo
echo ============================================================
echo.

:: Verificar arquivos necessários
set MISSING=0
for %%f in (main_app.py tmidas_gui.py mt5_bitget_bridge.py bitget_connector.py) do (
    if not exist "%%f" (
        echo ERRO: arquivo nao encontrado: %%f
        set MISSING=1
    )
)
if %MISSING%==1 (
    echo.
    echo Coloque todos os arquivos .py nesta pasta e tente novamente.
    pause
    exit /b 1
)

:: Criar pasta web se nao existir
if not exist "web\index.html" (
    echo AVISO: web\index.html nao encontrado - Mesa OTC sem interface web
)

:: Verificar/instalar PyInstaller
python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo Instalando PyInstaller...
    python -m pip install pyinstaller --quiet
)

:: Limpar builds anteriores
if exist build rmdir /s /q build
if exist dist  rmdir /s /q dist
if exist TMIDAS.spec del /q TMIDAS.spec

echo Gerando TMIDAS.exe (aguarde 2-3 minutos)...
echo.

:: --add-data só para web (não é módulo Python)
:: Arquivos .py são incluídos via --hidden-import ou automaticamente
if exist "web\index.html" (
    python -m PyInstaller ^
        --onefile ^
        --windowed ^
        --name "TMIDAS" ^
        --hidden-import "flask" ^
        --hidden-import "flask_cors" ^
        --hidden-import "requests" ^
        --hidden-import "dotenv" ^
        --hidden-import "werkzeug" ^
        --hidden-import "werkzeug.serving" ^
        --hidden-import "tmidas_gui" ^
        --hidden-import "tmidas_strategy" ^
        --hidden-import "mt5_bitget_bridge" ^
        --hidden-import "bitget_connector" ^
        --hidden-import "tkinter" ^
        --hidden-import "tkinter.ttk" ^
        --collect-all flask ^
        --collect-all flask_cors ^
        --collect-all werkzeug ^
        --add-data "web;web" ^
        main_app.py
) else (
    python -m PyInstaller ^
        --onefile ^
        --windowed ^
        --name "TMIDAS" ^
        --hidden-import "flask" ^
        --hidden-import "flask_cors" ^
        --hidden-import "requests" ^
        --hidden-import "dotenv" ^
        --hidden-import "werkzeug" ^
        --hidden-import "werkzeug.serving" ^
        --hidden-import "tmidas_gui" ^
        --hidden-import "tmidas_strategy" ^
        --hidden-import "mt5_bitget_bridge" ^
        --hidden-import "bitget_connector" ^
        --hidden-import "tkinter" ^
        --hidden-import "tkinter.ttk" ^
        --collect-all flask ^
        --collect-all flask_cors ^
        --collect-all werkzeug ^
        main_app.py
)

if errorlevel 1 (
    echo.
    echo ERRO ao gerar .exe. Veja mensagens acima.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo   Gerado com sucesso: dist\TMIDAS.exe
echo ============================================================
echo.
echo Para usar: copie dist\TMIDAS.exe para qualquer pasta com .env
echo.

start "" "%~dp0dist"
pause
