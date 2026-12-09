import re
from datetime import date, UTC

from . import clean
from .parse import plain


# Détecter les laboratoires est un choix de l'étudiant (filter.labo_minutes, 0 = jamais) : d'un établissement à
# l'autre, un bloc de 4 h peut être de la théorie. 240 est la valeur habituelle, à choisir soi-même.
DUREE_LABO = 240
TOLERANCE_LABO = 5


def utilise_des_codes(events):
    """Ce flux range-t-il ses cours sous des codes de matière (XX-AB101...) ? Certains établissements n'en ont pas :
    "sans code" ne veut alors rien dire."""
    return any(ev.subject()[0] for ev in events if ev.kind != "ferie" and not ev.manuel)


def est_evenement(k, codes, cfg, codes_utilises=True):
    """Un événement (rentrée, job day, mentorat, TOEIC...) plutôt qu'un cours. Sauf choix contraire de l'étudiant,
    c'est ce qu'HyperPlanning ne rattache à aucun code de matière (quand l'établissement en utilise).
    Le nombre de séances ne compte pas."""
    if k in cfg.as_course:
        return False
    if k in cfg.as_event:
        return True
    return codes_utilises and not codes


# Une séance de 4 h dont le mémo dit autre chose n'est pas un laboratoire (théorie, casus, coaching, CTF...).
MEMOS_PAS_LABO = ("théor", "theor", "casus", "coaching", "ctf", "conférence", "conference", "interro")


def est_labo(ev, cfg=None):
    """Une séance de cours de 4 h, sauf si son mémo dit que c'est autre chose ou si l'étudiant a
    marqué la matière "sans labo" (un séminaire, par exemple)."""
    if ev.allday or ev.manuel or ev.end is None:
        return False
    if (ev.fields.get("type") or "").strip().lower() != "cours":
        return False
    duree = DUREE_LABO if cfg is None else cfg.labo_minutes  # sans config : la valeur habituelle, pour les essais
    minutes = (ev.end - ev.start).total_seconds() / 60
    if not duree or abs(minutes - duree) > TOLERANCE_LABO:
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


def _norm(texte):
    """Minuscules, sans accents, espaces simples : "Groupe  2" et "groupe 2" sont le même mot."""
    return " ".join(plain(str(texte)).split())


def _texte(ev):
    """Tout ce que la séance dit d'elle-même : titre, groupes, TD, mémo, salle, enseignant..."""
    return " | ".join(_norm(m) for m in (ev.summary, *ev.fields.values()) if m)


def contient(texte, mot):
    """Le mot (ou l'expression) est dans le texte, en entier : "G1" ne se trouve pas dans "G10"."""
    mot = _norm(mot)
    return bool(mot) and re.search(r"(?<![a-z0-9])" + re.escape(mot) + r"(?![a-z0-9])", texte) is not None


def correspond(ev, regle, cfg):
    """Cette règle d'ignorance s'applique-t-elle à cette séance ?"""
    if regle["cours"] and regle["cours"] != key(ev, cfg):
        return False
    texte = _texte(ev)
    return contient(texte, regle["mot"]) and not (regle["sauf_si"] and contient(texte, regle["sauf_si"]))


def ignoree(ev, cfg):
    """Une séance que l'étudiant a choisi d'ignorer (l'autre groupe d'un cours, par exemple).
    Les séances ajoutées à la main et les jours fériés ne sont jamais ignorés."""
    if not cfg.ignorer or ev.manuel or ev.kind == "ferie":
        return False
    return any(correspond(ev, r, cfg) for r in cfg.ignorer)


def mots_possibles(events, cle=None, cfg=None):
    """Les groupes que le flux mentionne (promotions, regroupements, TD), pour proposer des mots à ignorer."""
    trouves = set()
    for ev in events:
        if ev.kind == "ferie" or ev.manuel or (cle and cfg and key(ev, cfg) != cle):
            continue
        for champ in ("promotion", "regroupement", "td"):
            for mot in str(ev.fields.get(champ, "")).split(","):
                if mot.strip():
                    trouves.add(mot.strip())
    return sorted(trouves, key=plain)


def split(events, cfg):
    """Renvoie les événements gardés et les matières pas encore classées."""
    gardes, nouvelles = [], {}
    for ev in events:
        if ev.kind == "ferie" or ev.manuel:
            gardes.append(ev)
            continue
        if ignoree(ev, cfg):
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
        if ev.kind == "ferie" or ev.manuel or ignoree(ev, cfg):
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
    avec_codes = any(r["codes"] for r in lignes.values())
    for r in lignes.values():
        r["status"] = status(r["key"], cfg)
        r["evenement"] = est_evenement(r["key"], r["codes"], cfg, avec_codes)
        if r["evenement"]:
            r["labos"] = 0
    return sorted(lignes.values(), key=lambda r: plain(r["name"]))


def evenements(events, cfg):
    """Les clés des matières rangées parmi les événements."""
    return {r["key"] for r in inventory(events, cfg) if r["evenement"]}


def evenement_de(ev, cfg, codes_utilises=True):
    """Cette séance appartient-elle à un événement ? (les séances ajoutées à la main n'en sont jamais)"""
    if ev.manuel:
        return False
    k = key(ev, cfg)
    return est_evenement(k, {ev.subject()[0]} - {None}, cfg, codes_utilises)


def same_name(rows):
    """Matières de même nom mais de codes différents (cours et examen, souvent)."""
    par_nom = {}
    for r in rows:
        if r["codes"]:
            par_nom.setdefault(plain(r["name"]), []).append(r)
    return [g for g in par_nom.values() if len(g) > 1]


def _instant(dt):
    return dt.astimezone(UTC)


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
