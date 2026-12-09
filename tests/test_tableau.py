"""Journal d'activité, statistiques, tableau de bord et liste de cours triée."""

from datetime import date, datetime, timedelta, UTC
from types import SimpleNamespace

from hpsync import activite, config, courses, gui, stats

from conftest import faire_cfg


def gardes(avant, cfg):
    return [e for e in avant if e.kind != "ferie" and courses.status(courses.key(e, cfg), cfg) != "exclu"]


# journal d'activité


def test_journal_vide_puis_dernieres_entrees():
    assert activite.lire()["derniers"] == [] and activite.lire()["dernier"] is None
    activite.enregistrer("sync", {"etat": "ok", "crees": 2, "modifies": 1, "supprimes": 0, "evenements": 40, "duree": 1.234})
    activite.enregistrer("sync", {"etat": "inchange", "evenements": 40})
    activite.enregistrer("sync", {"etat": "erreur", "message": "authentification CalDAV refusée"})
    j = activite.lire()
    assert j["dernier"]["etat"] == "erreur" and j["dernier_changement"]["crees"] == 2
    assert [e["etat"] for e in j["derniers"]] == ["erreur", "inchange", "ok"]


def test_premier_passage_et_reparation_ne_sont_pas_un_changement():
    activite.enregistrer("sync", {"etat": "premier", "crees": 120})
    activite.enregistrer("sync", {"etat": "repare", "crees": 3})
    j = activite.lire()
    assert j["dernier_changement"] is None and len(j["derniers"]) == 2


def test_journal_limite_et_fichier_abime():
    for _ in range(activite.MAX_DERNIERS + 5):
        activite.enregistrer("sync", {"etat": "inchange"})
    assert len(activite.lire()["derniers"]) == activite.MAX_DERNIERS
    activite.fichier().write_text("pas du json")
    assert activite.lire()["derniers"] == []


def test_anciens_compteurs_du_journal_sont_ignores():
    activite.fichier().write_text('{"total": 9, "erreurs": 2, "changements": 4, "derniers": []}')
    assert set(activite.lire()) == {"dernier", "dernier_changement", "derniers"}


# statistiques


def test_statistiques_comptent_les_seances_suivies(avant, cfg):
    st = stats.calculer(gardes(avant, cfg), cfg, date(2026, 12, 12))
    assert st["seances"] == 6 and st["heures"] == 12.0 and st["cours"] == 4
    assert st["a_venir"] == 4 and st["heures_a_venir"] == 8.0
    assert st["cette_semaine"] == 4.0 and st["moyenne_semaine"] == 6.0
    assert [(e["nom"], e["type"], e["date"]) for e in st["examens"]] == [("Réseaux avancés", "Examen écrit", "2026-12-17"), ("Projet", "Examen oral", "2026-12-18")]
    assert st["examens"][0]["jour"] == "jeudi 17/12" and st["examens"][0]["heures"] == "08:00 à 11:00"
    assert st["prochaine"]["date"] == "2026-12-15"


def test_statistiques_ignorent_feries_et_cours_exclus(avant, cfg):
    tout = stats.calculer(avant, cfg, date(2026, 12, 1))
    assert tout["seances"] == 8  # sans filtre : les 8 séances, jamais les 2 jours fériés
    assert stats.calculer([], cfg)["seances"] == 0 and stats.calculer([], cfg)["prochaine"] is None


def test_statistiques_comptent_les_seances_ajoutees_a_la_main(avant, cfg):
    from hpsync import manual

    seances = manual.seances([manual.valider({"name": "Karaté", "date": "10/12/2026", "start": "09:30", "end": "16:00"})], cfg.tz)
    st = stats.calculer(gardes(avant, cfg) + seances, cfg, date(2026, 12, 1))
    assert st["seances"] == 7 and st["heures"] == 18.5 and st["cours"] == 5


# activités ponctuelles


def test_est_evenement_par_defaut_et_selon_le_choix_de_l_etudiant():
    base = faire_cfg()
    assert courses.est_evenement("Mentorat", set(), base)  # pas de code de matière : un événement
    assert not courses.est_evenement("XX-A1", {"XX-A1"}, base)  # un cours reste un cours, même avec une seule séance
    force = faire_cfg(filter={"evenements": ["XX-A1"], "cours": ["Mentorat"]})
    assert courses.est_evenement("XX-A1", {"XX-A1"}, force)
    assert not courses.est_evenement("Mentorat", set(), force)


def test_liste_des_cours_triee_par_nombre_de_seances_sans_regroupement(monkeypatch):
    # trois cours de 6, 3 et 4 séances, une activité de 1 séance
    lignes = [
        {"key": "A", "name": "Zèbre", "codes": {"c1"}, "count": 3, "labos": 0, "next": None, "status": "inclus", "evenement": False},
        {"key": "B", "name": "Alpha", "codes": {"c2"}, "count": 6, "labos": 2, "next": date(2026, 12, 14), "status": "nouveau", "evenement": False},
        {"key": "C", "name": "Beta", "codes": {"c3"}, "count": 4, "labos": 0, "next": None, "status": "inclus", "evenement": False},
        {"key": "D", "name": "Soirée", "codes": set(), "count": 1, "labos": 0, "next": None, "status": "nouveau", "evenement": True},
    ]
    app = SimpleNamespace(events=[], data={}, configuree=True, cles=set())
    monkeypatch.setattr(courses, "inventory", lambda *a, **k: lignes)
    monkeypatch.setattr(gui.config, "from_dict", lambda d: SimpleNamespace(no_labs=set()))
    rendu = gui._lignes(app)
    assert [r["nom"] for r in rendu] == ["Alpha", "Beta", "Zèbre", "Soirée"]  # strictement par séances, activités comprises
    assert rendu[0]["seances"] == 6 and rendu[0]["nouveau"] and rendu[0]["prochaine"] == date(2026, 12, 14)
    assert rendu[3]["evenement"] and rendu[3]["nouveau"]


def test_nouvel_evenement_signale_dans_le_journal(capsys):
    from hpsync import cli

    cli.signaler_nouvelles({"A": "Soirée jeux", "B": "Réseaux"}, {"A"})
    lignes = capsys.readouterr().out.splitlines()
    assert "nouvel événement : A - Soirée jeux, ajoutée" in lignes
    assert "nouvelle matière : B - Réseaux, ajoutée" in lignes


# tableau de bord


def test_depuis():
    maintenant = datetime(2026, 12, 9, 14, 0, tzinfo=UTC)
    avant = lambda **kw: (maintenant - timedelta(**kw)).isoformat()
    assert gui.depuis(avant(seconds=20), maintenant) == "à l'instant"
    assert gui.depuis(avant(minutes=1), maintenant) == "il y a 1 minute"
    assert gui.depuis(avant(minutes=5), maintenant) == "il y a 5 minutes"
    assert gui.depuis(avant(hours=2), maintenant) == "aujourd'hui à 12:00"
    assert gui.depuis(avant(hours=20), maintenant) == "hier à 18:00"
    assert gui.depuis(avant(days=5), maintenant) == "le 04/12/2026 à 14:00"
    assert gui.depuis("n'importe quoi") == "jamais"


def test_un_cours_n_est_pas_un_examen_et_l_etiquette_d_hyperplanning_decide(avant, cfg):
    types = {e.fields.get("type") for e in avant if stats.est_examen(e)}
    assert types == {"Examen écrit", "Examen oral"}
    assert not any(stats.est_examen(e) for e in avant if (e.fields.get("type") or "") in ("Cours", "Asynchrone"))


def test_jour_court_et_nombre():
    assert gui.jour_court("vendredi 11/12") == "ven 11/12" and gui.jour_court("mercredi 06/01") == "mer 06/01"
    assert gui._nombre(17.25) == "17,25" and gui._nombre(8.0) == "8"


def test_salle_courte():
    assert gui.salle_courte("A.1.01, A.1.02, A.1.03") == "A.1.01 +2" and gui.salle_courte("D.2.05") == "D.2.05" and gui.salle_courte("") == ""


# laboratoires et classement cours ou événement


def _seance(evenements, uid_debut, heures_debut, minutes, type_="Cours"):
    from datetime import datetime as dt

    from hpsync.parse import Event

    debut = dt(2026, 12, 14, heures_debut, 0, tzinfo=UTC)
    return Event(uid_debut, debut, debut + timedelta(minutes=minutes), "S", "", {"matiere": "XX-AA101-A101 - Algo", "type": type_})


def test_un_bloc_de_4h_est_un_labo():
    assert courses.est_labo(_seance(None, "a", 8, 240))
    assert courses.est_labo(_seance(None, "b", 8, 235))  # quelques minutes d'écart, c'est encore 4 h
    assert not courses.est_labo(_seance(None, "c", 8, 110))
    assert not courses.est_labo(_seance(None, "d", 8, 260))
    assert not courses.est_labo(_seance(None, "e", 8, 240, "Examen oral"))  # un examen de 4 h n'est pas un labo


def test_une_seance_ajoutee_a_la_main_n_est_jamais_un_labo(cfg):
    from hpsync import manual

    (ev,) = manual.seances([manual.valider({"name": "Karaté", "date": "10/12/2026", "start": "09:00", "end": "13:00"})], cfg.tz)
    assert not courses.est_labo(ev)


def test_genre_examen_evenement_labo_asynchrone_cours(avant, cfg):
    genres = {e.uid_hp.split("-")[1]: stats.genre(e, cfg) for e in avant if e.kind != "ferie"}
    assert sorted(set(genres.values())) == ["Asynchrone", "Cours", "Examen"]
    assert stats.genre(_seance(None, "x", 8, 240), cfg) == "Labo"
    force = faire_cfg(filter={"evenements": ["XX-AA101-A101"]})
    assert stats.genre(_seance(None, "x", 8, 240), force) == "Événement"  # événement avant labo
    assert stats.genre(_seance(None, "y", 8, 240, "Examen écrit"), force) == "Examen"  # l'examen prime


def test_statistiques_comptent_les_labos_et_separent_cours_et_evenements(cfg):
    seances = [_seance(None, "a", 8, 240), _seance(None, "b", 8, 110), _seance(None, "c", 8, 240)]
    seances[1].start = seances[1].start.replace(day=15)
    seances[1].end = seances[1].end.replace(day=15)
    st = stats.calculer(seances, cfg, date(2026, 12, 1))
    assert st["labos"] == {"seances": 2, "heures": 8.0, "a_venir": 2}
    assert st["cours"] == 1 and st["evenements"] == 0
    force = faire_cfg(filter={"evenements": ["XX-AA101-A101"]})
    st = stats.calculer(seances, force, date(2026, 12, 1))
    assert st["cours"] == 0 and st["evenements"] == 1 and st["labos"]["seances"] == 0


def test_config_lit_le_classement_et_refuse_les_contradictions():
    cfg = faire_cfg(filter={"evenements": ["A"], "cours": ["Mentorat"]})
    assert cfg.as_event == {"A"} and cfg.as_course == {"Mentorat"}
    import pytest

    from hpsync.errors import HpError

    with pytest.raises(HpError, match="cours et événement"):
        faire_cfg(filter={"evenements": ["A"], "cours": ["A"]})
    with pytest.raises(HpError, match="liste de textes"):
        faire_cfg(filter={"evenements": "A"})


def test_le_classement_ne_declenche_pas_de_resynchronisation(tmp_path):
    base = (tmp_path / "a.toml", tmp_path / "b.toml")
    corps = '[feed]\nurl = "https://hp.example.test/ical?icalsecurise=X"\n[output]\nmode = "export"\n[filter]\ninclude = ["A"]\nexclude = []\n'
    base[0].write_text(corps)
    base[1].write_text(corps + 'evenements = ["A"]\ncours = ["B"]\n')
    for b in base:
        b.chmod(0o600)
    assert config.load(base[0]).digest == config.load(base[1]).digest


def test_un_cours_marque_sans_labo_n_a_pas_de_labo(cfg):
    seance = _seance(None, "a", 8, 240)
    assert courses.est_labo(seance, cfg)
    sans = faire_cfg(filter={"sans_labo": ["XX-AA101-A101"]})
    assert not courses.est_labo(seance, sans)
    assert stats.calculer([seance], sans, date(2026, 12, 1))["labos"]["seances"] == 0
    (ligne,) = courses.inventory([seance], sans)
    assert ligne["labos"] == 0


def test_le_memo_theorie_ou_coaching_n_est_pas_un_labo(cfg):
    for memo, attendu in (("THEORIE", False), ("COACHING", False), ("CTF jour 1", False), ("Salle L501", True), ("", True)):
        seance = _seance(None, "a", 8, 240)
        seance.fields["memo"] = memo
        assert courses.est_labo(seance, cfg) is attendu, memo


# statistiques utiles : prochaine séance, avancement, semaine type, à surveiller, examens


def _fixe(jour, heure, minutes, nom="Algo", type_="Cours", memo=""):
    from datetime import datetime as dt

    from hpsync.parse import Event

    debut = dt(2026, 12, jour, heure, 0, tzinfo=UTC)
    return Event(f"{nom}-{jour}-{heure}", debut, debut + timedelta(minutes=minutes), "S", "", {"matiere": f"XX-{nom[:2].upper()}101-A101 - {nom}", "type": type_, "memo": memo})


def _calcul(seances, cfg, jour=10, heure=9):
    from datetime import datetime as dt

    maintenant = dt(2026, 12, jour, heure, 0, tzinfo=UTC).astimezone(cfg.tz)
    return stats.calculer(seances, cfg, date(2026, 12, jour), maintenant)


def test_prochaine_seance_et_compte_a_rebours(cfg):
    st = _calcul([_fixe(9, 8, 110), _fixe(11, 10, 110, "Reseaux")], cfg, jour=10, heure=9)
    assert st["prochaine"]["titre"] == "Reseaux" and st["prochaine"]["date"] == "2026-12-11"
    assert st["prochaine"]["dans_minutes"] == 25 * 60 and st["prochaine"]["en_cours"] is False
    assert st["aujourdhui"] == []
    assert _calcul([_fixe(10, 8, 240)], cfg, heure=9)["prochaine"]["en_cours"] is True
    assert _calcul([_fixe(9, 8, 60)], cfg)["prochaine"] is None


def test_avancement_compte_les_heures_deja_faites(cfg):
    st = _calcul([_fixe(8, 8, 120), _fixe(9, 8, 120), _fixe(15, 8, 240)], cfg)
    (ligne,) = st["avancement"]
    assert ligne["heures"] == 8.0 and ligne["faites"] == 4.0 and ligne["pct"] == 50 and ligne["prochaine"] == "2026-12-15"


def test_les_evenements_n_ont_pas_d_avancement(cfg):
    ev = _fixe(11, 8, 120)
    ev.fields["matiere"] = "Soirée jeux"  # pas de code, alors que les autres cours en ont : un événement
    noms = [x["nom"] for x in _calcul([ev, _fixe(9, 8, 60)], cfg)["avancement"]]
    assert noms and "Soirée jeux" not in noms


def test_un_flux_sans_aucun_code_ne_range_rien_parmi_les_evenements(cfg):
    ev = _fixe(11, 8, 120)
    ev.fields["matiere"] = "Algèbre"  # cet établissement n'utilise pas de codes de matière
    st = _calcul([ev], cfg)
    assert [x["nom"] for x in st["avancement"]] == ["Algèbre"]


def test_les_examens_ne_comptent_pas_dans_les_journees_longues(cfg):
    st = _calcul([_fixe(7, 8, 110), _fixe(8, 8, 540, type_="Examen oral")], cfg)
    assert st["attention"] == []  # 9 h d'examen dans HyperPlanning : une fenêtre de passage, pas une journée de cours


def test_a_surveiller_chevauchement_enchainement_serre_et_journee_longue(cfg):
    seances = [
        _fixe(11, 8, 120, "Algo"), _fixe(11, 9, 120, "Reseaux"),  # chevauchement d'une heure
        _fixe(14, 8, 120, "Algo"), _fixe(14, 10, 120, "Reseaux"),  # aucun écart : serré
        _fixe(15, 8, 120, "Algo"), _fixe(15, 17, 120, "Reseaux"),  # journée de 11 h
    ]
    types = [(n["jour"], n["type"]) for n in _calcul(seances, cfg)["attention"]]
    assert ("vendredi 11/12", "Chevauchement") in types
    assert ("lundi 14/12", "Enchaînement serré") in types
    assert ("mardi 15/12", "Journée longue") in types


def test_jours_libres(cfg):
    st = _calcul([_fixe(10, 8, 60), _fixe(14, 8, 60), _fixe(16, 8, 60)], cfg)
    assert st["jours_libres"] == ["2026-12-11", "2026-12-15"]  # sam. et dim. ne comptent pas, et on s'arrête à la dernière séance


def test_examens_avec_compte_a_rebours_derniere_seance_et_ecart(cfg):
    seances = [_fixe(8, 8, 60, "Algo"), _fixe(11, 8, 60, "Algo"), _fixe(15, 8, 120, "Algo", "Examen écrit", "Théorie"), _fixe(18, 8, 120, "Reseaux", "Examen oral")]
    ex = _calcul(seances, cfg)["examens"]
    assert [e["jours_restants"] for e in ex] == [5, 8]
    assert ex[0]["derniere_seance"] == "2026-12-11" and ex[0]["ecart"] is None and ex[1]["ecart"] == 3 and ex[1]["derniere_seance"] == ""
