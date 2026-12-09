import re
from datetime import datetime

from .parse import plain

CAPACITE = re.compile(r"\s*-\s*\d+\s*pl(?:aces?)?\.?\s*$", re.I)
DOUBLE_CODE = re.compile(r"\s*\([A-Z]{2,4}-[^)]*\)")
PREFIXE = re.compile(r"^[A-Z]{2,4}-(?=[A-Za-z0-9]+\.)")
MAJUSCULES = re.compile(r"[^\W\d_]{2,}")


def local(dt, tz):
    if isinstance(dt, datetime):
        return dt.astimezone(tz)
    return dt


def when(dt, tz):
    dt = local(dt, tz)
    return dt.strftime("%d/%m %H:%M" if isinstance(dt, datetime) else "%d/%m")


def _memo_utile(memo, nom):
    return bool(memo) and plain(memo) not in plain(nom)


def title(ev, cfg):
    if ev.kind == "ferie":
        return ev.summary.strip()
    code, nom = ev.subject()
    nom = cfg.rename.get(code, nom)
    memo = ev.fields.get("memo", "").strip()
    texte = f"{nom} · {memo}" if _memo_utile(memo, nom) else nom

    type_ = ev.fields.get("type", "").strip()
    examen = re.match(r"exam\w*", plain(type_))
    if examen:
        genre = type_[examen.end():].strip().lower()
        texte = f"EXAMEN {genre} · {texte}" if genre else f"EXAMEN · {texte}"
    elif plain(type_).startswith("asynchrone"):
        texte += " (asynchrone)"
    return texte


def _local(salle):
    salle = CAPACITE.sub("", salle.strip())
    salle = DOUBLE_CODE.sub("", salle)
    return PREFIXE.sub("", salle).strip()


def location(ev):
    brut = ev.fields.get("salle") or ev.location
    salles = []
    for morceau in re.split(r"[,;]", brut):
        salle = _local(morceau)
        if salle and salle not in salles:
            salles.append(salle)
    return ", ".join(salles)


def _prof(texte):
    return MAJUSCULES.sub(lambda m: m.group().capitalize() if m.group().isupper() else m.group(), texte)


def description(ev):
    if ev.kind == "ferie":
        return ""
    return _prof(ev.fields.get("enseignant", "").strip())
