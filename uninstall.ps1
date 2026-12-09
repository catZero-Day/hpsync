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

# Windows garde parfois un fichier ouvert quelques instants (antivirus, indexation) : on reessaie,
# puis on laisse cmd essayer, et on le dit si le dossier est encore la.
for ($essai = 1; $essai -le 5 -and (Test-Path $Dossier); $essai++) {
    Remove-Item -Recurse -Force $Dossier -ErrorAction SilentlyContinue
    if (Test-Path $Dossier) { cmd /c rd /s /q $Dossier *> $null }
    if (Test-Path $Dossier) { Start-Sleep -Seconds 2 }
}
if (Test-Path $Dossier) {
    Write-Host "Attention : le dossier $Dossier n'a pas pu etre supprime en entier. Fermez hpsync, puis supprimez-le a la main."
}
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
