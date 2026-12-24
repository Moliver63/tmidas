' MesaOTC.vbs — Launcher silencioso da Mesa OTC
' Duplo clique → abre bridge em background → abre navegador na Mesa OTC
' Coloque este arquivo na mesma pasta que mt5_bitget_bridge.py

Option Explicit

Dim oShell, oFSO, sDir, sPython, sScript, sBrowser
Dim oHttp, i, bOnline

Set oShell = CreateObject("WScript.Shell")
Set oFSO   = CreateObject("Scripting.FileSystemObject")

' ── Pasta do script ──────────────────────────────────────────
sDir = oFSO.GetParentFolderName(WScript.ScriptFullName)

' ── Encontrar Python ─────────────────────────────────────────
sPython = ""
Dim aCandidatos(5)
aCandidatos(0) = "python"
aCandidatos(1) = "python3"
aCandidatos(2) = "C:\Python313\python.exe"
aCandidatos(3) = "C:\Python312\python.exe"
aCandidatos(4) = "C:\Python311\python.exe"
aCandidatos(5) = oShell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Python313\python.exe"

Dim j
For j = 0 To 5
    If aCandidatos(j) = "python" Or aCandidatos(j) = "python3" Then
        ' Testar se está no PATH
        On Error Resume Next
        Dim oExec
        Set oExec = oShell.Exec(aCandidatos(j) & " --version")
        If Err.Number = 0 Then
            sPython = aCandidatos(j)
            Exit For
        End If
        On Error GoTo 0
    ElseIf oFSO.FileExists(aCandidatos(j)) Then
        sPython = aCandidatos(j)
        Exit For
    End If
Next

If sPython = "" Then
    MsgBox "Python não encontrado." & vbCrLf & vbCrLf & _
           "Instale Python 3.11+ em python.org e tente novamente.", _
           vbCritical, "Mesa OTC — Erro"
    WScript.Quit 1
End If

' ── Verificar se bridge já está rodando ──────────────────────
bOnline = False
Set oHttp = CreateObject("WinHttp.WinHttpRequest.5.1")
On Error Resume Next
oHttp.Open "GET", "http://localhost:5000/health", False
oHttp.Send
If Err.Number = 0 And oHttp.Status = 200 Then
    bOnline = True
End If
On Error GoTo 0

' ── Iniciar bridge se não estiver rodando ────────────────────
sScript = sDir & "\mt5_bitget_bridge.py"

If Not oFSO.FileExists(sScript) Then
    MsgBox "Arquivo não encontrado:" & vbCrLf & sScript & vbCrLf & vbCrLf & _
           "Certifique-se de que MesaOTC.vbs está na mesma pasta que mt5_bitget_bridge.py", _
           vbCritical, "Mesa OTC — Erro"
    WScript.Quit 1
End If

If Not bOnline Then
    ' Criar script wrapper para suprimir console
    Dim sPyWrapper, sWrapperPath
    sWrapperPath = sDir & "\_mesa_launcher.pyw"
    
    ' .pyw roda sem janela de console no Windows
    Dim oFile
    Set oFile = oFSO.CreateTextFile(sWrapperPath, True)
    oFile.WriteLine "import subprocess, sys, os"
    oFile.WriteLine "os.chdir(r'" & sDir & "')"
    oFile.WriteLine "subprocess.Popen("
    oFile.WriteLine "    [sys.executable, r'" & sScript & "'],"
    oFile.WriteLine "    creationflags=0x08000000,"  ' CREATE_NO_WINDOW
    oFile.WriteLine "    cwd=r'" & sDir & "'"
    oFile.WriteLine ")"
    oFile.Close
    
    ' Executar o wrapper .pyw (sem console)
    oShell.Run """" & sPython & """ """ & sWrapperPath & """", 0, False
    
    ' Aguardar bridge ficar online (máx 15 segundos)
    For i = 1 To 30
        WScript.Sleep 500
        Set oHttp = CreateObject("WinHttp.WinHttpRequest.5.1")
        On Error Resume Next
        oHttp.Open "GET", "http://localhost:5000/health", False
        oHttp.SetTimeouts 1000, 1000, 1000, 1000
        oHttp.Send
        If Err.Number = 0 And oHttp.Status = 200 Then
            bOnline = True
            Exit For
        End If
        On Error GoTo 0
    Next
    
    If Not bOnline Then
        MsgBox "A bridge não iniciou após 15 segundos." & vbCrLf & vbCrLf & _
               "Verifique se as dependências estão instaladas:" & vbCrLf & _
               "pip install flask flask-cors requests", _
               vbExclamation, "Mesa OTC — Aviso"
    End If
End If

' ── Abrir navegador na Mesa OTC ──────────────────────────────
Dim sUrl
sUrl = "http://localhost:5000/mesa"

' Tentar abrir com o navegador padrão
oShell.Run "cmd /c start """" """ & sUrl & """", 0, False

' ── Limpar arquivo temporário após 3 segundos ────────────────
WScript.Sleep 3000
On Error Resume Next
If oFSO.FileExists(sDir & "\_mesa_launcher.pyw") Then
    oFSO.DeleteFile sDir & "\_mesa_launcher.pyw"
End If
On Error GoTo 0

WScript.Quit 0
