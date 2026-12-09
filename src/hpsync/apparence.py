"""Thème de la fenêtre : clair, sombre, ou celui de l'ordinateur."""

import os
import subprocess
import sys

MODES = ("systeme", "clair", "sombre")
DELAI = 2  # secondes : une commande du système qui ne répond pas ne doit pas figer la fenêtre


def _sortie(commande):
    """Ce que la commande affiche, ou "" si elle n'existe pas, échoue ou tarde trop."""
    try:
        r = subprocess.run(commande, capture_output=True, text=True, timeout=DELAI, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _windows():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as cle:
            return "clair" if winreg.QueryValueEx(cle, "AppsUseLightTheme")[0] else "sombre"
    except OSError:
        return "clair"


def _linux():
    if "dark" in os.environ.get("GTK_THEME", "").lower():
        return "sombre"
    schema = _sortie(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]).lower()
    if "dark" in schema:
        return "sombre"
    if "light" in schema:  # un choix explicite l'emporte sur le nom du thème GTK
        return "clair"
    for commande in (
        ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"],
        ["kreadconfig6", "--group", "General", "--key", "ColorScheme"],
        ["kreadconfig5", "--group", "General", "--key", "ColorScheme"],
    ):
        if "dark" in _sortie(commande).lower():
            return "sombre"
    return "clair"


def systeme():
    """"clair" ou "sombre", selon le réglage de l'ordinateur ("clair" quand on ne peut pas le savoir)."""
    if sys.platform == "win32":
        return _windows()
    if sys.platform == "darwin":
        return "sombre" if "dark" in _sortie(["defaults", "read", "-g", "AppleInterfaceStyle"]).lower() else "clair"
    return _linux()


def choix_valide(valeur):
    """Un réglage lu dans la config : "systeme" si ce n'est pas un des trois."""
    return valeur if valeur in MODES else "systeme"


def effectif(choix):
    """Le thème à afficher : "clair" ou "sombre"."""
    choix = choix_valide(choix)
    return systeme() if choix == "systeme" else choix
