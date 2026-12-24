# CriarAtalho.ps1 — Cria atalho da Mesa OTC na área de trabalho
# Execute uma vez: clique direito → Executar com PowerShell

$pasta     = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop   = [Environment]::GetFolderPath("Desktop")
$atalho    = "$desktop\Mesa OTC.lnk"
$launcher  = "$pasta\MesaOTC.vbs"

# Criar o atalho
$WshShell  = New-Object -ComObject WScript.Shell
$shortcut  = $WshShell.CreateShortcut($atalho)

$shortcut.TargetPath       = "wscript.exe"
$shortcut.Arguments        = """$launcher"""
$shortcut.WorkingDirectory = $pasta
$shortcut.Description      = "Mesa OTC — Converter BRL para USDT"
$shortcut.WindowStyle      = 1  # Normal

# Ícone: usa o ícone do Python se não tiver .ico personalizado
$icoPath = "$pasta\mesa_otc.ico"
if (Test-Path $icoPath) {
    $shortcut.IconLocation = $icoPath
} else {
    # Fallback: ícone do navegador Chrome ou Edge
    $chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
    $edge   = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    if (Test-Path $chrome) {
        $shortcut.IconLocation = "$chrome,0"
    } elseif (Test-Path $edge) {
        $shortcut.IconLocation = "$edge,0"
    }
}

$shortcut.Save()

Write-Host ""
Write-Host "✅ Atalho criado na área de trabalho: Mesa OTC.lnk" -ForegroundColor Green
Write-Host ""
Write-Host "Duplo clique no ícone para abrir a Mesa OTC." -ForegroundColor Cyan
Write-Host ""
Read-Host "Pressione Enter para fechar"
