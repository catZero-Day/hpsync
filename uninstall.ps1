# Desinstalle hpsync (Windows). La configuration et l'historique sont conserves.

# Certains environnements (GitHub Actions) lancent PowerShell en mode "Stop" : le moindre message d'erreur
# d'un programme (schtasks sans tache, par exemple) arreterait alors le script.
$ErrorActionPreference = "Continue"
$Dossier = Join-Path $env:LOCALAPPDATA "hpsync-app"
$Bin = Join-Path $Dossier "bin"
$Exe = Join-Path $Dossier "venv\Scripts\hpsync.exe"

if (Test-Path $Exe) { & $Exe auto off *> $null }
schtasks /query /tn hpsync *> $null
if ($LASTEXITCODE -eq 0) { schtasks /delete /tn hpsync /f *> $null }

Remove-Item -Recurse -Force $Dossier -ErrorAction SilentlyContinue
$raccourci = Join-Path ([Environment]::GetFolderPath("Programs")) "hpsync.lnk"
Remove-Item -Force $raccourci -ErrorAction SilentlyContinue

$chemin = [Environment]::GetEnvironmentVariable("Path", "User")
if ($chemin) {
    $reste = ($chemin -split ";") | Where-Object { $_ -and $_ -ne $Bin }
    [Environment]::SetEnvironmentVariable("Path", ($reste -join ";"), "User")
}

Write-Host "hpsync est desinstalle."
Write-Host "Votre configuration et votre historique sont conserves (dossier %LOCALAPPDATA%\hpsync)."
Write-Host "Les mots de passe restent dans le Gestionnaire d'identification (entrees hpsync et hpsync-smtp)."

# schtasks (aucune tache a supprimer) laisse un code de sortie 1 : la desinstallation a pourtant reussi.
# Pas de "exit" : avec "irm | iex" il fermerait la fenetre PowerShell de l'utilisateur.
$global:LASTEXITCODE = 0
