from datetime import date, timezone

from . import clean
from .parse import plain


DUREE_LABO = 240  # minutes : un laboratoire est toujours un bloc de 4 h
TOLERANCE_LABO = 5


def est_evenement(k, codes, cfg):
    """Un événement (rentrée, job day, mentorat, TOEIC...) plutôt qu'un cours. Sauf choix contraire de l'étudiant,
    c'est ce qu'HyperPlanning ne rattache à aucun code de matière. Le nombre de séances ne compte pas."""
    if k in cfg.as_course:
        return False
    if k in cfg.as_event:
        return True
    return not codes


# Une séance de 4 h dont le mémo dit autre chose n'est pas un laboratoire (théorie, casus, coaching, CTF...).
MEMOS_PAS_LABO = ("théor", "theor", "casus", "coaching", "ctf", "conférence", "conference", "interro")


def est_labo(ev, cfg=None):
    """Une séance de cours de 4 h, sauf si son mémo dit que c'est autre chose ou si l'étudiant a
    marqué la matière "sans labo" (un séminaire, par exemple)."""
    if ev.allday or ev.manuel or ev.end is None:
        return False
    if (ev.fields.get("type") or "").strip().lower() != "cours":
        return False
    minutes = (ev.end - ev.start).total_seconds() / 60
    if abs(minutes - DUREE_LABO) > TOLERANCE_LABO:
        return False
    memo = (ev.fields.get("memo") or "").lower()
    if any(mot in memo for mot in MEMOS_PAS_LABO):
        return False
    return cfg is None or key(ev, cfg) not in cfg.no_labs


def key(ev, cfg):
    code, nom = ev.subject()
    if code:
        return cfg.group_of.get(code, code)
    return nom


def status(k, cfg):
    if k in cfg.exclude:
        return "exclu"
    if k in cfg.include:
        return "inclus"
    return "nouveau"


def split(events, cfg):
    """Renvoie les événements gardés et les matières pas encore classées."""
    gardes, nouvelles = [], {}
    for ev in events:
        if ev.kind == "ferie" or ev.manuel:
            gardes.append(ev)
            continue
        k = key(ev, cfg)
        if k in cfg.exclude:
            continue
        gardes.append(ev)
        if k not in cfg.include:
            code, nom = ev.subject()
            nouvelles.setdefault(k, cfg.rename.get(code, nom))
    return gardes, nouvelles


def inventory(events, cfg, today=None):
    today = today or date.today()
    lignes = {}
    for ev in events:
        if ev.kind == "ferie" or ev.manuel:
            continue
        k = key(ev, cfg)
        code, nom = ev.subject()
        r = lignes.setdefault(
            k,
            {"key": k, "codes": set(), "name": cfg.rename.get(code, nom), "count": 0, "labos": 0, "next": None},
        )
        if code:
            r["codes"].add(code)
        r["count"] += 1
        r["labos"] += est_labo(ev, cfg)
        jour = clean.local(ev.start, cfg.tz)
        jour = jour.date() if hasattr(jour, "date") else jour
        if jour >= today and (r["next"] is None or jour < r["next"]):
            r["next"] = jour
    for r in lignes.values():
        r["status"] = status(r["key"], cfg)
        r["evenement"] = est_evenement(r["key"], r["codes"], cfg)
        if r["evenement"]:
            r["labos"] = 0
    return sorted(lignes.values(), key=lambda r: plain(r["name"]))


def evenements(events, cfg):
    """Les clés des matières rangées parmi les événements."""
    return {r["key"] for r in inventory(events, cfg) if r["evenement"]}


def evenement_de(ev, cfg):
    """Cette séance appartient-elle à un événement ? (les séances ajoutées à la main n'en sont jamais)"""
    if ev.manuel:
        return False
    k = key(ev, cfg)
    return est_evenement(k, {ev.subject()[0]} - {None}, cfg)


def same_name(rows):
    """Matières de même nom mais de codes différents (cours et examen, souvent)."""
    par_nom = {}
    for r in rows:
        if r["codes"]:
            par_nom.setdefault(plain(r["name"]), []).append(r)
    return [g for g in par_nom.values() if len(g) > 1]


def _instant(dt):
    return dt.astimezone(timezone.utc)


def conflicts(events, cfg):
    """Paires de séances qui se chevauchent (cours différents, hors journées entières)."""
    seances = sorted(
        (e for e in events if e.kind == "cours" and not e.allday),
        key=lambda e: _instant(e.start),
    )
    paires = []
    for i, a in enumerate(seances):
        fin_a = _instant(a.end or a.start)
        for b in seances[i + 1:]:
            if _instant(b.start) >= fin_a:
                break
            if key(a, cfg) != key(b, cfg):
                paires.append((a, b))
    return paires
