"""Chiffres sur l'horaire suivi : charge horaire, répartition, prochaines séances."""

from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from typing import NamedTuple

from . import clean, courses, message
from .parse import plain

SERRE_MINUTES = 15  # moins que ça entre deux séances : à peine le temps de changer de salle
JOURNEE_LONGUE_HEURES = 8  # présence de la première à la dernière séance
SEMAINES_LIBRES = 4


class Seance(NamedTuple):
    debut: datetime
    heures: float
    nom: str
    genre: str
    ev: object
    fin: datetime


def est_examen(ev):
    """Seule l'étiquette d'HyperPlanning compte : le type de la séance commence par "Exam" (Examen, Exam...)."""
    return plain((ev.fields.get("type") or "").strip()).startswith("exam")


def genre(ev, cfg, codes_utilises=True):
    """Examen, Événement, Labo, Asynchrone ou Cours. L'examen prime : le TOEIC est un événement mais reste un examen."""
    if est_examen(ev):
        return "Examen"
    if courses.evenement_de(ev, cfg, codes_utilises):
        return "Événement"
    if courses.est_labo(ev, cfg):
        return "Labo"
    return "Asynchrone" if (ev.fields.get("type") or "").strip().lower() == "asynchrone" else "Cours"


def _hm(instant):
    return f"{instant:%H:%M}"


def _jours(seances):
    """Les séances groupées par date, dans l'ordre."""
    par_date = defaultdict(list)
    for x in seances:
        par_date[x.debut.date()].append(x)
    return dict(sorted(par_date.items()))


def _prochaine(seances, maintenant, cfg):
    for x in seances:
        if x.fin > maintenant:
            minutes = max(int((x.debut - maintenant).total_seconds() // 60), 0)
            return message.fiche_evenement(x.ev, cfg) | {"date": x.debut.date().isoformat(), "genre": x.genre, "dans_minutes": minutes, "en_cours": x.debut <= maintenant}
    return None


def _aujourdhui(seances, aujourdhui, maintenant, cfg):
    return [message.fiche_evenement(x.ev, cfg) | {"genre": x.genre, "fini": x.fin <= maintenant, "en_cours": x.debut <= maintenant < x.fin} for x in seances if x.debut.date() == aujourdhui]


def _avancement(seances, maintenant):
    """Pour chaque cours : les heures déjà faites sur le total de l'année."""
    lignes = {}
    for x in seances:
        ligne = lignes.setdefault(x.nom, {"nom": x.nom, "heures": 0.0, "faites": 0.0, "seances": 0, "seances_faites": 0, "prochaine": ""})
        ligne["heures"] += x.heures
        ligne["seances"] += 1
        if x.fin <= maintenant:
            ligne["faites"] += x.heures
            ligne["seances_faites"] += 1
        elif not ligne["prochaine"]:
            ligne["prochaine"] = x.debut.date().isoformat()
    sortie = []
    for ligne in lignes.values():
        ligne["pct"] = round(100 * ligne["faites"] / ligne["heures"]) if ligne["heures"] else 0
        ligne["heures"], ligne["faites"] = round(ligne["heures"], 1), round(ligne["faites"], 1)
        sortie.append(ligne)
    return sorted(sortie, key=lambda x: (-x["heures"], x["nom"]))


def _jours_libres(seances, aujourdhui):
    """Les jours de semaine sans aucune séance dans les prochaines semaines."""
    occupes = {x.debut.date() for x in seances}
    dernier = max(occupes) if occupes else aujourdhui
    limite = min(aujourdhui + timedelta(weeks=SEMAINES_LIBRES), dernier)
    jour, libres = aujourdhui, []
    while jour <= limite:
        if jour.weekday() < 5 and jour not in occupes:
            libres.append(jour.isoformat())
        jour += timedelta(days=1)
    return libres


def _attention(seances, aujourdhui):
    """Ce qui mérite un coup d'oeil dans les jours qui viennent : chevauchements, enchaînements serrés, journées longues."""
    notes = []
    for jour, liste in _jours([x for x in seances if x.debut.date() >= aujourdhui]).items():
        etiquette = f"{message.JOURS[jour.weekday()]} {jour:%d/%m}"
        for a, b in zip(liste, liste[1:]):
            ecart = (b.debut - a.fin).total_seconds() / 60
            if ecart < 0 and a.nom != b.nom:
                notes.append({"date": jour.isoformat(), "jour": etiquette, "type": "Chevauchement", "texte": f"{a.nom} et {b.nom}, {_hm(b.debut)} à {_hm(min(a.fin, b.fin))}"})
            elif 0 <= ecart < SERRE_MINUTES and a.nom != b.nom:
                notes.append({"date": jour.isoformat(), "jour": etiquette, "type": "Enchaînement serré", "texte": f"{a.nom} puis {b.nom}, {int(ecart)} min entre les deux"})
        presence = (max(x.fin for x in liste) - min(x.debut for x in liste)).total_seconds() / 3600
        if presence >= JOURNEE_LONGUE_HEURES:
            notes.append({"date": jour.isoformat(), "jour": etiquette, "type": "Journée longue", "texte": f"{_hm(liste[0].debut)} à {_hm(max(x.fin for x in liste))}, {presence:g} h sur place".replace(".", ",")})
    return notes


def _examens(seances, aujourdhui, cfg):
    """Les examens à venir, avec le compte à rebours, la dernière séance du cours avant l'examen et l'écart avec l'examen précédent."""
    par_nom = defaultdict(list)  # début des séances de cours, par matière
    for x in seances:
        if not est_examen(x.ev):
            par_nom[x.nom].append(x.debut)
    sortie, precedent = [], None
    for x in seances:
        if x.debut.date() < aujourdhui or not est_examen(x.ev):
            continue
        ligne = _examen(x.ev, x.debut, x.nom, cfg)
        avant = max((d for d in par_nom[x.nom] if d < x.debut), default=None)
        ligne["jours_restants"] = (x.debut.date() - aujourdhui).days
        ligne["derniere_seance"] = avant.date().isoformat() if avant else ""
        ligne["ecart"] = (x.debut.date() - precedent).days if precedent else None
        precedent = x.debut.date()
        sortie.append(ligne)
    return sortie


def calculer(events, cfg, aujourdhui=None, maintenant=None):
    """events : les événements gardés (cours suivis et séances ajoutées), pas les fériés."""
    if maintenant is None:
        maintenant = datetime.now(cfg.tz) if aujourdhui is None else datetime.combine(aujourdhui, time.min, tzinfo=cfg.tz)
        maintenant = maintenant.astimezone(cfg.tz)  # sans fuseau configuré : celui de la machine
    aujourdhui = aujourdhui or maintenant.date()
    seances = []
    codes_utilises = courses.utilise_des_codes(events)
    for ev in events:
        if ev.kind != "cours" or ev.allday:
            continue
        debut = clean.local(ev.start, cfg.tz)
        fin = clean.local(ev.end, cfg.tz) if ev.end is not None else debut
        heures = max((fin - debut).total_seconds(), 0) / 3600
        code, nom = ev.subject()
        nom = cfg.rename.get(code, nom)
        seances.append(Seance(debut, heures, nom, genre(ev, cfg, codes_utilises), ev, fin))
    seances.sort(key=lambda s: s[0])

    evenements, par_semaine = set(), Counter()
    for debut, heures, nom, _g, ev, _fin in seances:
        if courses.evenement_de(ev, cfg, codes_utilises):
            evenements.add(nom)
        par_semaine[(debut.date() - timedelta(days=debut.weekday())).isoformat()] += heures

    total = sum(s[1] for s in seances)
    # un examen occupe souvent toute une journée dans HyperPlanning (fenêtre de passage) : il fausserait les journées longues
    cours_normaux = [s for s in seances if s.genre != "Examen"]
    labos = [s for s in seances if s[3] == "Labo"]
    a_venir = [s for s in seances if s[0].date() >= aujourdhui]
    lundi = aujourdhui - timedelta(days=aujourdhui.weekday())
    semaines = sorted(par_semaine.items())
    return {
        "seances": len(seances),
        "heures": round(total, 1),
        "cours": len({s.nom for s in seances} - evenements),
        "evenements": len(evenements),
        "labos": {
            "seances": len(labos),
            "heures": round(sum(s[1] for s in labos), 1),
            "a_venir": sum(s[0].date() >= aujourdhui for s in labos),
        },
        "a_venir": len(a_venir),
        "heures_a_venir": round(sum(s[1] for s in a_venir), 1),
        "cette_semaine": round(par_semaine.get(lundi.isoformat(), 0.0), 1),
        "moyenne_semaine": round(total / len(semaines), 1) if semaines else 0.0,
        "examens": _examens(seances, aujourdhui, cfg),
        "prochaine": _prochaine(seances, maintenant, cfg),
        "aujourdhui": _aujourdhui(seances, aujourdhui, maintenant, cfg),
        "avancement": _avancement([x for x in seances if x.genre not in ("Événement",)], maintenant),
        "jours_libres": _jours_libres(seances, aujourdhui),
        "attention": _attention(cours_normaux, aujourdhui),
    }


def _examen(ev, debut, nom, cfg):
    f = message.fiche_evenement(ev, cfg)
    return {
        "date": debut.date().isoformat(),
        "jour": f["jour"],
        "heures": f["heures"],
        "nom": nom,
        "type": (ev.fields.get("type") or "").strip(),
        "memo": (ev.fields.get("memo") or "").strip(),
        "salle": f["salle"],
    }
