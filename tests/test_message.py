from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import icalendar as ical

from hpsync import message

BXL = ZoneInfo("Europe/Brussels")


def comp(titre="Programmation", debut=datetime(2026, 12, 14, 7, 15, tzinfo=timezone.utc), fin=datetime(2026, 12, 14, 9, 15, tzinfo=timezone.utc), salle="D.2.05", prof="Valentin"):
    c = ical.Event()
    c.add("summary", titre)
    c.add("dtstart", debut)
    if fin is not None:
        c.add("dtend", fin)
    if salle:
        c.add("location", salle)
    if prof:
        c.add("description", prof)
    return c


def test_fiche_en_heure_locale_avec_le_jour_de_la_semaine():
    f = message.fiche(comp(), BXL)
    assert f == {"titre": "Programmation", "jour": "lundi 14/12", "heures": "08:15 à 10:15", "salle": "D.2.05", "enseignant": "Valentin", "details": []}


def test_fiche_journee_entiere():
    f = message.fiche(comp("Noël", date(2026, 12, 25), date(2026, 12, 26), "", ""), BXL)
    assert f["jour"] == "vendredi 25/12" and f["heures"] == "toute la journée"
    assert message.ajout(f) == "Ajouté : Noël, vendredi 25/12\n  toute la journée"


def test_ajout_et_suppression_donnent_titre_jour_heure_salle_enseignant():
    f = message.fiche(comp(), BXL)
    assert message.ajout(f) == "Ajouté : Programmation, lundi 14/12\n  08:15 à 10:15, salle D.2.05, Valentin"
    assert message.suppression(f) == "Supprimé : Programmation, lundi 14/12\n  08:15 à 10:15, salle D.2.05, Valentin"


def test_ajout_sans_salle_ni_enseignant():
    f = message.fiche(comp(salle="", prof=""), BXL)
    assert message.ajout(f).endswith("\n  08:15 à 10:15")


def test_modification_ne_montre_que_ce_qui_change():
    avant = message.fiche(comp(), BXL)
    apres = message.fiche(comp(debut=datetime(2026, 12, 14, 8, 15, tzinfo=timezone.utc), fin=datetime(2026, 12, 14, 10, 15, tzinfo=timezone.utc), salle="A.2.01"), BXL)
    assert message.modification(avant, apres) == (
        "Modifié : Programmation, lundi 14/12\n  Heure : 08:15 à 10:15 -> 09:15 à 11:15\n  Salle : D.2.05 -> A.2.01"
    )


def test_modification_valeur_retiree_ou_ajoutee_et_sans_difference_visible():
    avant = message.fiche(comp(), BXL)
    assert "Enseignant : Valentin -> aucun" in message.modification(avant, message.fiche(comp(prof=""), BXL))
    sans_changement = message.modification(avant, avant)
    assert "Détails mis à jour" in sans_changement and "->" not in sans_changement


def test_court_pour_la_bulle():
    assert message.court("Modifié : X, lundi 14/12\n  Salle : A -> B\n  Heure : 8 -> 9") == "Modifié : X, lundi 14/12 (Salle : A -> B)"
    assert message.court("Ajouté : X, lundi 14/12\n  08:15 à 10:15, salle A") == "Ajouté : X, lundi 14/12 à 08:15"
    assert message.court("Supprimé : X, mardi 15/12\n  toute la journée") == "Supprimé : X, mardi 15/12"


def test_fiche_evenement_ne_garde_que_l_utile(avant, cfg):
    ev = next(e for e in avant if e.uid_hp.startswith("Cours-1001-1-"))
    f = message.fiche_evenement(ev, cfg)
    assert f["titre"] == "Programmation · Théorie" and f["enseignant"] == "Dupont Jean" and f["salle"] == "A.1.01"
    # "Type : Cours" est banal, la matière, la promotion, les groupes et la salle détaillée sont redondants
    assert f["details"] == [["Mémo", "Théorie"], ["TD", "TD1"]]


def test_le_type_est_garde_quand_il_n_est_pas_banal(avant, cfg):
    ev = next(e for e in avant if e.fields.get("type") == "Examen écrit")
    assert ["Type", "Examen écrit"] in message.fiche_evenement(ev, cfg)["details"]


def test_ajout_sans_doublon_ni_precision_inutile(avant, cfg):
    ev = next(e for e in avant if e.uid_hp.startswith("Cours-1001-1-"))
    texte = message.ajout(message.fiche_evenement(ev, cfg))
    assert texte.split("\n")[0].startswith("Ajouté : Programmation · Théorie, ") and " à " not in texte.split("\n")[0]
    for inutile in ("Matière", "Promotion", "Regroupement", "Enseignant(s)", "Salle(s)", "Type : Cours", "pl."):
        assert inutile not in texte
    assert "Dupont Jean" in texte and "  TD : TD1" in texte.split("\n")


def test_modification_ne_montre_que_les_champs_qui_changent():
    base = {"titre": "Réseaux", "jour": "lundi 14/12", "heures": "08:15 à 10:15", "salle": "A", "enseignant": "X", "details": [["Type", "Cours"], ["TD", "TD1"]]}
    apres = {**base, "details": [["Type", "Examen écrit"]]}
    assert message.modification(base, apres) == "Modifié : Réseaux, lundi 14/12\n  Type : Cours -> Examen écrit\n  TD : TD1 -> aucun"


def test_fiche_d_une_seance_ajoutee_a_la_main(cfg):
    from hpsync import manual

    (ev,) = manual.seances([manual.valider({"name": "Karaté", "date": "10/12/2026", "start": "09:30", "end": "16:00", "teacher": "Sensei"})], cfg.tz)
    f = message.fiche_evenement(ev, cfg)
    assert f["titre"] == "Karaté" and f["heures"] == "09:30 à 16:00" and f["enseignant"] == "Sensei" and f["details"] == []
