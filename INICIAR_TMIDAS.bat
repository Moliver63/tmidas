@echo off
title TMIDAS PRO - Launcher
color 0B

echo.
echo  ============================================================
echo   TMIDAS PRO  ^|  Sistema de Trading Automatizado
echo   Bitget Futures  ^|  Bot de Alta Frequencia
echo  ============================================================
echo.

:: ── Verificar Python ────────────────────────────────────────────────────────
python --version >nul 2>&1
IF ERRORLEVEL 1 (
    echo  [ERRO] Python nao encontrado!
    echo  Instale em: https://www.python.org/downloads/
    pause
    exit /b 1
)

:: ── Instalar dependencias se necessario ─────────────────────────────────────
echo  [1/3] Verificando dependencias...
pip install flask requests python-dotenv werkzeug matplotlib mplfinance --quiet --exists-action i
IF ERRORLEVEL 1 (
    echo  [AVISO] Algumas dependencias podem nao ter instalado. Continuando...
)
echo  [OK] Dependencias verificadas.
echo.

:: ── Verificar arquivos ───────────────────────────────────────────────────────
IF NOT EXIST "mt5_bitget_bridge.py" (
    echo  [ERRO] mt5_bitget_bridge.py nao encontrado!
    echo  Certifique-se de que todos os arquivos estao na mesma pasta.
    pause
    exit /b 1
)
IF NOT EXIST "tmidas_gui.py" (
    echo  [ERRO] tmidas_gui.py nao encontrado!
    pause
    exit /b 1
)
IF NOT EXIST "bitget_connector.py" (
    echo  [ERRO] bitget_connector.py nao encontrado!
    pause
    exit /b 1
)

:: ── Renomear _env para .env se necessario ────────────────────────────────────
IF EXIST "_env" IF NOT EXIST ".env" (
    echo  [INFO] Renomeando _env para .env...
    copy "_env" ".env" >nul
    echo  [OK] .env criado.
)

echo  [2/3] Iniciando Bridge (servidor Flask)...
start "TMIDAS Bridge" /min python mt5_bitget_bridge.py
echo  [OK] Bridge iniciando em background.
echo.

:: ── Aguardar bridge ficar online ─────────────────────────────────────────────
echo  [3/3] Aguardando Bridge ficar online...
:WAIT_LOOP
timeout /t 2 /nobreak >nul
curl -s http://127.0.0.1:5000/health >nul 2>&1
IF ERRORLEVEL 1 (
    echo  [...] Aguardando...
    GOTO WAIT_LOOP
)
echo  [OK] Bridge online!
echo.

:: ── Iniciar GUI ──────────────────────────────────────────────────────────────
echo  Iniciando TMIDAS PRO GUI...
echo  ============================================================
echo.
python tmidas_gui.py

:: ── Encerrar bridge ao fechar a GUI ─────────────────────────────────────────
echo.
echo  GUI encerrada. Parando Bridge...
taskkill /FI "WindowTitle eq TMIDAS Bridge*" /F >nul 2>&1
echo  Sistema encerrado.
pause
