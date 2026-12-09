"""Mise à jour de hpsync depuis GitHub : y a-t-il une version plus récente, et son installation.

Le seul appel réseau est une requête GET vers l'API publique de GitHub, sans identifiant ni donnée
personnelle, et seulement quand l'étudiant clique sur "Vérifier".
"""

import contextlib
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, feed, tls
from .errors import HpError

DEPOT = "catZero-Day/hpsync"
API = f"https://api.github.com/repos/{DEPOT}/releases/latest"
ETIQUETTE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
MAX_REPONSE = 1024 * 1024
COMMANDE_MANUELLE = {
    "windows": "irm https://raw.githubusercontent.com/catZero-Day/hpsync/main/install.ps1 | iex",
    "unix": "curl -fsSL https://raw.githubusercontent.com/catZero-Day/hpsync/main/install.sh | sh",
}


def numero(texte):
    """(1, 0, 2) pour "v1.0.2", None si ce n'est pas un numéro de version simple."""
    m = ETIQUETTE.match(str(texte).strip())
    return tuple(int(x) for x in m.groups()) if m else None


def plus_recente(actuelle, derniere):
    a, d = numero(actuelle), numero(derniere)
    return a is not None and d is not None and d > a


def derniere_version(timeout=15):
    """L'étiquette de la dernière version publiée (par exemple "v1.0.2")."""
    requete = urllib.request.Request(API, headers={"User-Agent": f"hpsync/{__version__}", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.build_opener(feed._MemeHote, urllib.request.HTTPSHandler(context=tls.contexte())).open(requete, timeout=timeout) as r:
            corps = r.read(MAX_REPONSE + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise HpError("aucune version n'est encore publiée sur GitHub") from None
        if e.code in (403, 429):
            raise HpError("GitHub limite les requêtes, réessayez dans une heure") from None
        raise HpError(f"GitHub répond {e.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raison = getattr(e, "reason", e)
        raise HpError(f"GitHub injoignable ({tls.AIDE if isinstance(raison, ssl.SSLCertVerificationError) else type(raison).__name__})") from None
    if len(corps) > MAX_REPONSE:
        raise HpError("réponse de GitHub trop grosse, abandon")
    try:
        etiquette = json.loads(corps)["tag_name"]
    except (ValueError, KeyError, TypeError):
        raise HpError("réponse de GitHub illisible") from None
    # l'étiquette finit dans une adresse de téléchargement : on n'accepte qu'un numéro de version
    if not isinstance(etiquette, str) or numero(etiquette) is None:
        raise HpError("numéro de version inattendu sur GitHub")
    return etiquette


def installation_geree():
    """Vrai si hpsync a été installé par install.sh ou install.ps1 : lui seul peut se mettre à jour sans abîmer autre chose
    (une installation pour développeur ou pipx se met à jour autrement)."""
    return "hpsync-app" in Path(sys.prefix).parts


def commande_manuelle():
    return COMMANDE_MANUELLE["windows" if os.name == "nt" else "unix"]


def adresse(etiquette):
    if numero(etiquette) is None:
        raise HpError("numéro de version invalide")
    return f"https://github.com/{DEPOT}/archive/refs/tags/{etiquette}.zip"


def page_de_la_version(etiquette):
    return f"https://github.com/{DEPOT}/releases/tag/{etiquette}"


def _python():
    """Sous Windows, hpsync-gui tourne avec pythonw.exe, qui n'a pas de sortie standard : pip passe par python.exe."""
    exe = Path(sys.executable)
    if os.name == "nt" and exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return sys.executable


def _lancer(args, timeout):
    options = {"capture_output": True, "text": True, "timeout": timeout, "check": False}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(args, **options)  # noqa: S603 - liste d'arguments fixe, adresse construite et validée plus haut


def installer(etiquette):
    """Installe la version donnée dans l'environnement de hpsync et renvoie le numéro réellement installé."""
    if not installation_geree():
        raise HpError("hpsync n'a pas été installé par le script d'installation, relancez-le pour le mettre à jour")
    python = _python()
    try:
        r = _lancer([python, "-m", "pip", "install", "--upgrade", "--quiet", "--disable-pip-version-check", adresse(etiquette)], 900)
    except (OSError, subprocess.TimeoutExpired):
        raise HpError("installation impossible ou trop longue") from None
    if r.returncode != 0:
        detail = (r.stderr or r.stdout).strip().splitlines()
        raise HpError(f"installation échouée : {detail[-1][:150] if detail else r.returncode}")
    # on relit la version dans un nouveau processus : celui-ci a encore l'ancien code en mémoire
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        v = _lancer([python, "-c", "import hpsync; print(hpsync.__version__)"], 60)
        installee = v.stdout.strip()
        if v.returncode == 0 and numero(installee) == numero(etiquette):
            return installee
    raise HpError("la mise à jour s'est terminée mais la nouvelle version n'est pas détectée, relancez l'installation")
