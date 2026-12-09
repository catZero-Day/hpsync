import sys
import traceback
from datetime import datetime
from pathlib import Path

import platformdirs

_verbose = False


def set_verbose(value):
    global _verbose
    _verbose = value


def info(msg):
    print(msg)


def debug(msg):
    if _verbose:
        print(msg, file=sys.stderr)


def warn(msg):
    print(f"attention : {msg}", file=sys.stderr)


def fichier_erreurs():
    return Path(platformdirs.user_data_dir("hpsync")) / "erreur.log"


def crash(exc):
    """Note une erreur inattendue dans erreur.log et renvoie le chemin du fichier (None si l'écriture échoue).

    Seuls le type et les lignes de code sont écrits, jamais le message de l'erreur : il peut contenir le lien
    HyperPlanning, qui est un secret.
    """
    lignes = "".join(traceback.format_tb(exc.__traceback__))
    texte = f"{datetime.now().astimezone():%Y-%m-%d %H:%M:%S} {type(exc).__name__}\n{lignes}\n"
    chemin = fichier_erreurs()
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        try:
            ancien = chemin.read_text(encoding="utf-8")[-20000:]
        except OSError:
            ancien = ""
        chemin.write_text(ancien + texte, encoding="utf-8")
    except OSError:
        return None
    return chemin
