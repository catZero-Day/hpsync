"""Texte des alertes : une fiche par séance, trois sortes de changement."""

import re
from datetime import datetime

from . import clean

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

# Seuls ces champs de la description sont utiles : le reste (matière, promotion, groupes,
# enseignants, salles) est déjà dans le titre, la salle ou l'enseignant de la fiche.
ETIQUETTES = {"type": "Type", "memo": "Mémo", "td": "TD"}
TYPE_BANAL = "cours"  # inutile de préciser "Type : Cours"


def _quand(debut, fin):
    if not isinstance(debut, datetime):
        return "toute la journée"
    return f"{debut:%H:%M} à {fin:%H:%M}" if isinstance(fin, datetime) else f"{debut:%H:%M}"


def fiche(comp, tz):
    """Ce qu'on sait d'une séance, depuis son composant iCalendar (agenda de l'étudiant)."""
    debut = comp.get("DTSTART")
    if debut is None:
        return {"titre": str(comp.get("SUMMARY", "")), "jour": "", "heures": "", "salle": "", "enseignant": "", "details": []}
    debut = clean.local(debut.dt, tz)
    fin = comp.get("DTEND")
    fin = clean.local(fin.dt, tz) if fin is not None else None
    return {
        "titre": str(comp.get("SUMMARY", "")).strip(),
        "jour": f"{JOURS[debut.weekday()]} {debut:%d/%m}",
        "heures": _quand(debut, fin),
        "salle": str(comp.get("LOCATION", "")).strip(),
        "enseignant": str(comp.get("DESCRIPTION", "")).strip().splitlines()[0] if comp.get("DESCRIPTION") else "",
        "details": [],
    }


def fiche_evenement(ev, cfg):
    """Ce qu'il faut savoir d'une séance, depuis l'événement d'HyperPlanning."""
    debut = clean.local(ev.start, cfg.tz)
    fin = clean.local(ev.end, cfg.tz) if ev.end is not None else None
    details = []
    if not ev.manuel:
        for cle, nom in ETIQUETTES.items():
            valeur = ev.fields.get(cle, "").strip()
            if valeur and not (cle == "type" and valeur.lower() == TYPE_BANAL):
                details.append([nom, valeur])
    return {
        "titre": clean.title(ev, cfg),
        "jour": f"{JOURS[debut.weekday()]} {debut:%d/%m}",
        "heures": _quand(debut, fin),
        "salle": clean.location(ev),
        "enseignant": clean.description(ev),
        "details": details,
    }


def nettoyer(f):
    """Une fiche gardée par une version plus bavarde : on retire ce qui n'est plus affiché."""
    garde = [[n, v] for n, v in f.get("details") or [] if n in ETIQUETTES.values() and not (n == "Type" and v.lower() == TYPE_BANAL)]
    return {**f, "details": garde}


def _lignes_details(f):
    return [f"  {nom} : {valeur}" for nom, valeur in f.get("details") or []]


def _resume_ligne(f):
    parts = [f["heures"], f"salle {f['salle']}" if f["salle"] else "", f["enseignant"]]
    return "  " + ", ".join(x for x in parts if x)


def ajout(f):
    return "\n".join([f"Ajouté : {f['titre']}, {f['jour']}", _resume_ligne(f)] + _lignes_details(f))


def suppression(f):
    return "\n".join([f"Supprimé : {f['titre']}, {f['jour']}", _resume_ligne(f)] + _lignes_details(f))


def modification(avant, apres):
    """Seulement ce qui a changé, l'ancienne valeur puis la nouvelle."""
    lignes = [f"Modifié : {avant['titre']}, {avant['jour']}"]
    corps = []
    for cle, nom in (("titre", "Intitulé"), ("jour", "Jour"), ("heures", "Heure"), ("salle", "Salle"), ("enseignant", "Enseignant")):
        a, b = avant[cle] or "aucun", apres[cle] or "aucun"
        if a != b:
            corps.append(f"  {nom} : {a} -> {b}")
    anciens = dict(avant.get("details") or [])
    nouveaux = dict(apres.get("details") or [])
    for nom in list(nouveaux) + [n for n in anciens if n not in nouveaux]:
        a, b = anciens.get(nom, "aucun"), nouveaux.get(nom, "aucun")
        if a != b:
            corps.append(f"  {nom} : {a} -> {b}")
    return "\n".join(lignes + (corps or ["  Détails mis à jour"]))


def court(bloc):
    """Version d'une ligne pour la bulle : l'heure pour un ajout ou une suppression, le premier changement pour une modification."""
    lignes = bloc.split("\n")
    suite = lignes[1].strip() if len(lignes) > 1 else ""
    if lignes[0].startswith("Modifié") and suite:
        return f"{lignes[0]} ({suite})"
    debut = re.match(r"\d\d:\d\d", suite)
    return f"{lignes[0]} à {debut.group()}" if debut else lignes[0]
