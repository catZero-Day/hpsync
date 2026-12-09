import hashlib
import re
from datetime import date, datetime, time, timezone

from .errors import HpError
from .parse import Event

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MAX_ENTREES = 300
SUFFIXE_UID = "-hpsync"

HEURE = re.compile(r"^\s*(\d{1,2})\s*[:hH]\s*(\d{2})\s*$")


def _heure(texte, nom):
    m = HEURE.match(str(texte))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise HpError(f"{nom} : heure invalide (exemple 08:15)")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def lire_date(texte, nom):
    """Accepte JJ/MM/AAAA ou AAAA-MM-JJ."""
    texte = str(texte).strip()
    try:
        if "/" in texte:
            j, m, a = texte.split("/")
            jour = date(int(a), int(m), int(j))
        else:
            jour = date.fromisoformat(texte)
    except ValueError:
        raise HpError(f"{nom} : date invalide (exemple 14/12/2026)") from None
    if not 2000 <= jour.year <= 2100:
        raise HpError(f"{nom} : date invalide (exemple 14/12/2026)")
    return jour


def valider(brut):
    """Une séance : un cours, une date, des heures. Renvoie l'entrée nettoyée ou lève HpError."""
    if "weekday" in brut or "from" in brut:
        raise HpError("ancien format de cours ajouté (répété chaque semaine) : ajoutez chaque séance avec sa date")
    nom = str(brut.get("name", "")).strip()
    if not nom:
        raise HpError("le nom du cours est obligatoire")
    jour = lire_date(brut.get("date", ""), "date")
    debut, fin = _heure(brut.get("start", ""), "début"), _heure(brut.get("end", ""), "fin")
    if fin <= debut:
        raise HpError("la fin doit être après le début")
    cle = f"{nom}|{jour.isoformat()}|{debut}".encode()
    return {
        "id": str(brut.get("id") or hashlib.sha256(cle).hexdigest()[:8]),
        "name": nom,
        "date": jour.isoformat(),
        "start": debut,
        "end": fin,
        "location": str(brut.get("location", "")).strip(),
        "teacher": str(brut.get("teacher", "")).strip(),
    }


def seances(entrees, tz):
    """Un événement par séance saisie."""
    events = []
    for m in entrees:
        jour = date.fromisoformat(m["date"])
        debut = datetime.combine(jour, time.fromisoformat(m["start"]), tzinfo=tz)
        fin = datetime.combine(jour, time.fromisoformat(m["end"]), tzinfo=tz)
        events.append(
            Event(
                uid=f"Manuel-{m['id']}{SUFFIXE_UID}",
                start=debut.astimezone(timezone.utc),
                end=fin.astimezone(timezone.utc),
                summary=m["name"],
                location=m["location"],
                fields={"matiere": m["name"], "enseignant": m["teacher"], "manuel": "1"},
            )
        )
    return events
