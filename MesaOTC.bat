@echo off
:: MesaOTC.bat — Launcher da Mesa OTC
:: Garante que roda sempre da pasta onde o .bat está

:: Mudar para a pasta do próprio .bat (resolve problema de cwd)
cd /d "%~dp0"

title Mesa OTC

:: ── Verificar se bridge já está rodando ──────────────────────
curl -s --max-time 2 http://localhost:5000/health >nul 2>&1
if %errorlevel% == 0 goto :abrir

:: ── Iniciar bridge sem janela de terminal ────────────────────
echo Iniciando bridge...

:: Criar script .pyw temporário (roda sem console no Windows)
echo import subprocess,sys,os > "%~dp0_launch_temp.pyw"
echo os.chdir(r"%~dp0") >> "%~dp0_launch_temp.pyw"
echo subprocess.Popen([sys.executable,r"%~dp0mt5_bitget_bridge.py"],cwd=r"%~dp0",creationflags=0x08000000) >> "%~dp0_launch_temp.pyw"

start "" /b pythonw "%~dp0_launch_temp.pyw"
if errorlevel 1 (
    start "" /b /min python "%~dp0mt5_bitget_bridge.py"
)

:: ── Aguardar bridge ficar online (máx 20s) ───────────────────
set /a tentativas=0
:aguardar
set /a tentativas+=1
if %tentativas% gtr 40 goto :timeout
timeout /t 1 /nobreak >nul
curl -s --max-time 1 http://localhost:5000/health >nul 2>&1
if %errorlevel% neq 0 goto :aguardar

:: ── Abrir navegador ──────────────────────────────────────────
:abrir
start "" "http://localhost:5000/mesa"

:: Limpar temporário
timeout /t 3 /nobreak >nul
if exist "%~dp0_launch_temp.pyw" del "%~dp0_launch_temp.pyw"
goto :fim

:timeout
echo.
echo Aviso: bridge demorou mais de 20s para iniciar.
echo Verifique com: python mt5_bitget_bridge.py
pause

:fim
exit
