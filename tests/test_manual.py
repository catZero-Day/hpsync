from argparse import Namespace
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from icalendar import Calendar

from hpsync import caldav_sync, cli, config, courses, feed, gui, ics, manual, state
from hpsync.errors import HpError

from conftest import FIXTURES, FauxAgenda, lire

SAISIE = {
    "name": "Programmation 3",
    "date": "14/12/2026",
    "start": "08:15",
    "end": "10:15",
    "location": "IE-D.2.05 (IE-L.331) - 24 pl.",
    "teacher": "VALENTIN",
}


def test_valider_normalise_la_saisie():
    m = manual.valider(SAISIE)
    assert (m["date"], m["start"], m["end"]) == ("2026-12-14", "08:15", "10:15")
    assert manual.valider({**SAISIE, "start": "8h15", "date": "2026-12-14"})["start"] == "08:15"
    assert manual.valider({**SAISIE, "date": " 4/1/2027 "})["date"] == "2027-01-04"


@pytest.mark.parametrize(
    "changement",
    [
        {"name": " "},
        {"start": "25:00"},
        {"start": "abc"},
        {"end": "08:15"},
        {"end": "07:00"},
        {"date": "31/02/2026"},
        {"date": ""},
        {"date": "pas une date"},
        {"date": "14/12/1999"},
        {"date": "14/12/2101"},
    ],
)
def test_valider_refuse(changement):
    with pytest.raises(HpError):
        manual.valider({**SAISIE, **changement})


def test_ancien_format_repete_chaque_semaine_refuse_avec_un_message_clair():
    with pytest.raises(HpError, match="chaque séance avec sa date"):
        manual.valider({"name": "X", "weekday": "lundi", "from": "14/12/2026", "to": "11/01/2027", "start": "08:15", "end": "10:15"})


def test_l_id_est_stable_et_garde():
    a = manual.valider(SAISIE)
    assert a["id"] == manual.valider(SAISIE)["id"]
    assert a["id"] != manual.valider({**SAISIE, "date": "15/12/2026"})["id"]
    assert manual.valider({**SAISIE, "id": "abc12345"})["id"] == "abc12345"


def test_une_saisie_une_seance_sans_repetition():
    m = manual.valider(SAISIE)
    (ev,) = manual.seances([m], timezone.utc)
    assert ev.start.date() == date(2026, 12, 14)
    assert ev.uid == f"Manuel-{m['id']}-hpsync" and ev.manuel and ev.kind == "cours" and not ev.allday


def test_des_horaires_differents_chaque_semaine():
    entrees = [
        manual.valider({**SAISIE, "date": "14/12/2026", "start": "08:15", "end": "10:15"}),
        manual.valider({**SAISIE, "date": "22/12/2026", "start": "13:00", "end": "16:00"}),
        manual.valider({**SAISIE, "date": "07/01/2027", "start": "10:30", "end": "12:30"}),
    ]
    events = manual.seances(entrees, timezone.utc)
    assert [(e.start.date(), e.start.hour, e.end.hour) for e in events] == [(date(2026, 12, 14), 8, 10), (date(2026, 12, 22), 13, 16), (date(2027, 1, 7), 10, 12)]
    assert len({e.uid for e in events}) == 3


def test_une_seance_un_jour_ferie_est_gardee():
    # c'est l'étudiant qui choisit la date : rien n'est sauté en douce
    (ev,) = manual.seances([manual.valider({**SAISIE, "date": "25/12/2026"})], timezone.utc)
    assert ev.start.date() == date(2026, 12, 25)


def test_heure_locale_convertie_en_utc_avec_le_changement_d_heure():
    bruxelles = ZoneInfo("Europe/Brussels")
    (hiver,) = manual.seances([manual.valider({**SAISIE, "date": "14/12/2026"})], bruxelles)
    (ete,) = manual.seances([manual.valider({**SAISIE, "date": "15/06/2026"})], bruxelles)
    assert hiver.start == datetime(2026, 12, 14, 7, 15, tzinfo=timezone.utc)
    assert ete.start == datetime(2026, 6, 15, 6, 15, tzinfo=timezone.utc)


def cfg_avec_manuel(**extra):
    data = {
        "feed": {"url": "https://hp.example.test/a?icalsecurise=X"},
        "output": {"timezone": "UTC"},
        "filter": {"include": ["XX-PR101-P101", "XX-RS102-R102A", "XX-SM301-S301", "XX-PJ401-J401"], "exclude": ["XX-LG201-AL1", "XX-LG202-NL1"]},
        "subjects": [{"codes": ["XX-RS102-R102A", "XX-SY102-R102X"]}],
        "manual": [SAISIE],
    }
    data.update(extra)
    return config.from_dict(data)


def test_config_valide_et_roundtrip_toml():
    import tomllib

    cfg = cfg_avec_manuel()
    assert cfg.manual[0]["name"] == "Programmation 3"
    data = {"feed": {"url": "https://h.example.test/x"}, "manual": cfg.manual}
    relu = tomllib.loads(config.dump(data))
    assert relu["manual"] == [{k: v for k, v in cfg.manual[0].items() if v != ""}]
    assert config.from_dict(relu).manual == cfg.manual


def test_config_refuse_une_saisie_invalide_une_liste_trop_longue_ou_un_doublon():
    with pytest.raises(HpError):
        cfg_avec_manuel(manual=[{**SAISIE, "end": "07:00"}])
    with pytest.raises(HpError, match="deux fois"):
        cfg_avec_manuel(manual=[SAISIE, SAISIE])
    with pytest.raises(HpError, match="trop longue"):
        cfg_avec_manuel(manual=[{**SAISIE, "id": f"i{i}"} for i in range(manual.MAX_ENTREES + 1)])


def test_cours_ajoute_dans_la_sortie_ics_sans_etre_signale_comme_nouveau():
    cfg = cfg_avec_manuel(manual=[SAISIE, {**SAISIE, "date": "22/12/2026", "start": "13:00", "end": "16:00"}])
    tout = cli.ajouter_manuel(lire("feed_anonymise.ics"), cfg)
    gardes, nouvelles = courses.split(tout, cfg)
    assert "Programmation 3" not in nouvelles.values()
    sortie = Calendar.from_ical(ics.render(ics.prepare(gardes, cfg), cfg))
    manuels = [e for e in sortie.walk("VEVENT") if str(e["UID"]).startswith("Manuel-")]
    assert len(manuels) == 2
    assert sorted(str(e["DTSTART"].dt.hour) for e in manuels) == ["13", "8"]
    premier = next(e for e in manuels if e["DTSTART"].dt.hour == 8)
    assert str(premier["SUMMARY"]) == "Programmation 3" and str(premier["LOCATION"]) == "D.2.05" and str(premier["DESCRIPTION"]) == "Valentin"


def test_inventaire_ne_liste_pas_les_cours_ajoutes():
    cfg = cfg_avec_manuel()
    noms = {r["name"] for r in courses.inventory(cli.ajouter_manuel(lire("feed_anonymise.ics"), cfg), cfg)}
    assert "Programmation 3" not in noms


def test_chevauchement_avec_un_cours_ajoute():
    cfg = cfg_avec_manuel(manual=[{**SAISIE, "name": "Droit", "date": "11/12/2026", "start": "08:00", "end": "09:00"}])
    # le 11/12 à 08:15 il y a Programmation : chevauchement avec la séance ajoutée
    gardes, _ = courses.split(cli.ajouter_manuel(lire("feed_anonymise.ics"), cfg), cfg)
    assert [(a.subject()[1], b.subject()[1]) for a, b in courses.conflicts(gardes, cfg)] == [("Droit", "Programmation")]


def test_synchro_cree_met_a_jour_et_supprime_les_seances_ajoutees(tmp_path, monkeypatch):
    agenda = FauxAgenda()
    agenda.ajouter_perso("perso-123")
    brut = (FIXTURES / "feed_anonymise.ics").read_bytes()
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: (brut, {}))
    monkeypatch.setattr(caldav_sync, "open_calendar", lambda cfg, mdp: agenda)
    monkeypatch.setattr(state, "state_path", lambda cfg: tmp_path / "state.json")
    chemin = tmp_path / "config.toml"

    def ecrire(manuels):
        data = {
            "feed": {"url": "https://hp.example.test/a?icalsecurise=X"},
            "output": {"mode": "sync", "timezone": "UTC"},
            "caldav": {"url": "https://dav.example.test", "username": "etu", "calendar": "Horaire", "password": "mdp"},
            "subjects": [{"codes": ["XX-RS102-R102A", "XX-SY102-R102X"]}],
            "filter": {"include": ["XX-PR101-P101", "XX-RS102-R102A", "XX-SM301-S301", "XX-PJ401-J401"], "exclude": ["XX-LG201-AL1", "XX-LG202-NL1"]},
            "manual": manuels,
        }
        chemin.write_text(config.dump(data), encoding="utf-8")
        chemin.chmod(0o600)

    args = Namespace(config=str(chemin), dry_run=False, force=False, verbose=False)
    une = manual.valider(SAISIE)
    deux = manual.valider({**SAISIE, "date": "22/12/2026", "start": "13:00", "end": "16:00"})
    ecrire([une, deux])
    cli.cmd_sync(args)
    assert sum(u.startswith("Manuel-") for u in agenda.objets) == 2

    # la séance du 22/12 est déplacée à 14h : même identifiant, nouvelle heure
    ecrire([une, {**deux, "start": "14:00", "end": "17:00"}])
    cli.cmd_sync(args)
    assert "T140000Z" in agenda.objets[f"Manuel-{deux['id']}-hpsync"].data.replace("\r", "")

    ecrire([])
    cli.cmd_sync(args)
    assert not any(u.startswith("Manuel-") for u in agenda.objets)
    assert "perso-123" in agenda.objets  # l'agenda de l'étudiant n'est jamais touché


def test_logique_fenetre_ajout_modification_suppression(tmp_path, monkeypatch):
    brut = (FIXTURES / "feed_anonymise.ics").read_bytes()
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: (brut, {}))
    app = gui.Appli(tmp_path / "config.toml")
    gui.charger_flux(app, "https://hp.example.test/a?icalsecurise=X")
    gui.choisir_cours(app, [])
    gui.enregistrer_agenda(app, {"cible": "fichier", "fichier": str(tmp_path / "h.ics")})

    gui.sauver_manuel(app, SAISIE)
    gui.sauver_manuel(app, {**SAISIE, "date": "22/12/2026"})  # une autre séance du même cours
    assert len(config.load(app.chemin).manual) == 2
    ident = app.data["manual"][0]["id"]
    gui.sauver_manuel(app, {**SAISIE, "start": "09:00"}, index=0)
    assert app.data["manual"][0]["id"] == ident and app.data["manual"][0]["start"] == "09:00"
    with pytest.raises(HpError):
        gui.sauver_manuel(app, {**SAISIE, "end": "01:00"})
    assert len(app.data["manual"]) == 2
    assert "2 séances ajoutées" in gui.resume(app)
    gui.lancer(app, False)
    assert "Programmation 3" in (tmp_path / "h.ics").read_text()
    gui.supprimer_manuel(app, 0)
    gui.supprimer_manuel(app, 0)
    assert config.load(app.chemin).manual == []
