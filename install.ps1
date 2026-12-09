# Installe hpsync pour l'utilisateur courant (Windows 10 et 11), sans droits administrateur.
# Relancer le script met hpsync a jour.
# Les messages sont sans accent : PowerShell 5.1 lit mal l'UTF-8 sans BOM.

# Certains environnements (GitHub Actions) lancent PowerShell en mode "Stop" : le moindre message d'erreur
# d'un programme (schtasks sans tache, par exemple) arreterait alors le script.
$ErrorActionPreference = "Continue"

# HPSYNC_REF : une version precise (par exemple v1.0.0) au lieu de la derniere (main).
$Ref = if ($env:HPSYNC_REF) { $env:HPSYNC_REF } else { "main" }
$Source = if ($env:HPSYNC_SOURCE) { $env:HPSYNC_SOURCE } else { "https://github.com/catZero-Day/hpsync/archive/$Ref.zip" }
$Dossier = Join-Path $env:LOCALAPPDATA "hpsync-app"
$Venv = Join-Path $Dossier "venv"
$Bin = Join-Path $Dossier "bin"

function Trouver-Python {
    $essais = @(
        @{ Exe = "py"; Args = @("-3.13") },
        @{ Exe = "py"; Args = @("-3.12") },
        @{ Exe = "py"; Args = @("-3.11") },
        @{ Exe = "py"; Args = @("-3.14") },
        @{ Exe = "python"; Args = @() }
    )
    foreach ($e in $essais) {
        if (-not (Get-Command $e.Exe -ErrorAction SilentlyContinue)) { continue }
        try {
            & $e.Exe @($e.Args) -c "import sys; sys.exit(int(sys.version_info < (3, 11)))" 2>$null
            if ($LASTEXITCODE -eq 0) { return $e }
        } catch { }
    }
    return $null
}

$py = Trouver-Python
if (-not $py) {
    throw "Python 3.11 ou plus recent est necessaire. Installez-le depuis https://www.python.org/downloads/ (cochez Add python.exe to PATH), puis relancez ce script."
}

Write-Host "Installation dans $Dossier"
New-Item -ItemType Directory -Force $Dossier | Out-Null
& $py.Exe @($py.Args) -m venv --clear $Venv
if ($LASTEXITCODE -ne 0) { throw "Creation de l'environnement impossible." }

$vpy = Join-Path $Venv "Scripts\python.exe"
& $vpy -m pip install --quiet $Source
if ($LASTEXITCODE -ne 0) { throw "Telechargement ou installation impossible. Verifiez la connexion." }

# Deux petites commandes, pour ne pas mettre python et pip dans le PATH.
New-Item -ItemType Directory -Force $Bin | Out-Null
Set-Content -Path (Join-Path $Bin "hpsync.cmd") -Encoding ASCII -Value '@"%LOCALAPPDATA%\hpsync-app\venv\Scripts\hpsync.exe" %*'
Set-Content -Path (Join-Path $Bin "hpsync-gui.cmd") -Encoding ASCII -Value '@start "" "%LOCALAPPDATA%\hpsync-app\venv\Scripts\hpsync-gui.exe"'

$chemin = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $chemin) { $chemin = "" }
if (($chemin -split ";") -notcontains $Bin) {
    [Environment]::SetEnvironmentVariable("Path", ($chemin.TrimEnd(";") + ";" + $Bin).TrimStart(";"), "User")
    Write-Host "Ouvrez une nouvelle fenetre PowerShell pour que la commande hpsync soit trouvee."
}

# Raccourci dans le menu Demarrer.
$lien = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath("Programs")) "hpsync.lnk"))
$lien.TargetPath = Join-Path $Venv "Scripts\hpsync-gui.exe"
$lien.Save()

& $vpy -c "import tkinter" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "tkinter est absent : la fenetre ne s'ouvrira pas. Reinstallez Python depuis python.org en gardant l'option tcl/tk."
}

Write-Host "hpsync est installe. Lancez : hpsync gui (ou le raccourci hpsync du menu Demarrer)."

# Le test de tkinter peut laisser un code de sortie 1 : l'installation a pourtant reussi (le message le dit deja).
$global:LASTEXITCODE = 0
