"""Journal des passages de hpsync : de quoi afficher le tableau de bord et les statistiques."""

import json
from datetime import datetime
from pathlib import Path

import platformdirs

from . import state

MAX_DERNIERS = 30


def fichier():
    return Path(platformdirs.user_data_dir("hpsync")) / "activite.json"


def _vide():
    return {"total": 0, "erreurs": 0, "changements": 0, "dernier": None, "dernier_changement": None, "derniers": []}


def lire():
    try:
        donnees = json.loads(fichier().read_text(encoding="utf-8"))
        if isinstance(donnees, dict):
            return {**_vide(), **donnees}
    except (OSError, ValueError):
        pass
    return _vide()


def enregistrer(mode, resultat):
    """resultat : {"etat": "ok" | "premier" | "repare" | "inchange" | "erreur", ...compteurs}."""
    entree = {
        "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": mode,
        "etat": resultat.get("etat", "ok"),
        "crees": int(resultat.get("crees", 0)),
        "modifies": int(resultat.get("modifies", 0)),
        "supprimes": int(resultat.get("supprimes", 0)),
        "evenements": int(resultat.get("evenements", 0)),
        "duree": round(float(resultat.get("duree", 0)), 1),
        "message": str(resultat.get("message", ""))[:200],
    }
    donnees = lire()
    donnees["total"] += 1
    donnees["dernier"] = entree
    if entree["etat"] == "erreur":
        donnees["erreurs"] += 1
    elif entree["etat"] == "ok":
        donnees["changements"] += entree["crees"] + entree["modifies"] + entree["supprimes"]
        if entree["crees"] + entree["modifies"] + entree["supprimes"]:
            donnees["dernier_changement"] = entree
    donnees["derniers"] = ([entree] + donnees["derniers"])[:MAX_DERNIERS]
    state.write_atomic(fichier(), json.dumps(donnees, ensure_ascii=False, indent=1).encode())
