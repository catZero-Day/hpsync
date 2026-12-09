import json
from argparse import Namespace

import pytest

from hpsync import caldav_sync, cli, config, feed, notify, parse, state, verrou
from hpsync.errors import HpError

from conftest import FIXTURES, FauxAgenda, lire, uid


def flux_avec(uids, matiere="XX-PR101-P101 - Programmation", debut="20261214T071500Z", fin="20261214T091500Z"):
    corps = "".join(
        f"BEGIN:VEVENT\r\nUID:{u}\r\nDTSTART:{debut}\r\nDTEND:{fin}\r\nSUMMARY:Cours\r\n"
        f"DESCRIPTION:Matière : {matiere}\r\nEND:VEVENT\r\n"
        for u in uids
    )
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + corps + "END:VCALENDAR\r\n").encode()


# 1. identifiants

@pytest.mark.parametrize(
    "brut",
    [
        "Cours-1-1-Dupont_Jean-Index-Education",
        "Cours-2-1-D'Hondt_Jean-Index-Education",
        "Cours-3-1-Lefèvre_Zoé-Index-Education",
        "Cours-4-1-Van Damme_Jan-Index-Education",
        "Cours-5-1-a@b+c-Index-Education",
    ],
)
def test_tout_identifiant_est_accepte_et_anonymisé(brut):
    (ev,) = parse.parse_feed(flux_avec([brut]))
    assert ev.uid == uid(brut) and ev.uid_hp == brut
    assert parse.UID_OK.match(ev.uid) and ev.uid.endswith("-Index-Education") and ev.uid.startswith("hp-")
    nom = brut.split("-")[3]
    assert nom not in ev.uid


def test_identifiant_stable_et_distinct():
    assert uid("A") == uid("A") != uid("B")


def test_identifiant_vide_ou_enorme_ignore():
    evs = parse.parse_feed(flux_avec(["ok-1", "x" * 600]))
    assert [e.uid_hp for e in evs] == ["ok-1"]


def test_le_nom_de_l_etudiant_n_est_jamais_ecrit_dans_l_agenda(tmp_path, monkeypatch):
    agenda = FauxAgenda()
    brut = flux_avec(["Cours-1-1-D'Hondt_Jean-Index-Education"])
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: (brut, {}))
    monkeypatch.setattr(caldav_sync, "open_calendar", lambda cfg, mdp: agenda)
    monkeypatch.setattr(state, "state_path", lambda cfg: tmp_path / "state.json")
    chemin = ecrire_config(tmp_path)
    cli.cmd_sync(Namespace(config=str(chemin), dry_run=False, force=False, verbose=False))
    assert len(agenda.objets) == 1
    assert not any("Hondt" in u or "Hondt" in o.data for u, o in agenda.objets.items())
    assert "Hondt" not in (tmp_path / "state.json").read_text()


# 3. verrou

def test_deux_mises_a_jour_en_meme_temps_refusees():
    with verrou.exclusif():
        with pytest.raises(HpError, match="déjà en cours"):
            with verrou.exclusif():
                pass
    with verrou.exclusif():  # libéré après usage
        pass


def test_le_verrou_est_libere_meme_apres_une_erreur():
    with pytest.raises(RuntimeError):
        with verrou.exclusif():
            raise RuntimeError("boum")
    with verrou.exclusif():
        pass


def test_synchro_refusee_si_une_autre_tourne(monde):
    with verrou.exclusif():
        with pytest.raises(HpError, match="déjà en cours"):
            monde.passage()
        with pytest.raises(HpError, match="déjà en cours"):
            cli.cmd_export(Namespace(config=str(monde.chemin), dry_run=True, force=False, verbose=False))
    assert monde.agenda.ecritures == 0


# 3. réparation et migration

def ecrire_config(tmp_path):
    data = {
        "feeds": [{"url": "https://hp.example.test/a?icalsecurise=X"}],
        "output": {"mode": "sync", "timezone": "UTC"},
        "caldav": {"url": "https://dav.example.test", "username": "etu", "calendar": "Horaire", "password": "mdp"},
        "filter": {"include": ["XX-PR101-P101", "XX-RS102-R102A", "XX-SM301-S301", "XX-PJ401-J401", "XX-LG201-AL1", "XX-LG202-NL1", "XX-GE501-E501"], "exclude": []},
        "subjects": [{"codes": ["XX-RS102-R102A", "XX-SY102-R102X"]}],
    }
    chemin = tmp_path / "config.toml"
    chemin.write_text(config.dump(data), encoding="utf-8")
    chemin.chmod(0o600)
    return chemin


@pytest.fixture
def monde(tmp_path, monkeypatch):
    """Serveur d'école qui répond 304 quand on lui présente le bon etag."""
    agenda = FauxAgenda()
    agenda.ajouter_perso("perso-1")
    flux = {"corps": (FIXTURES / "feed_anonymise.ics").read_bytes(), "appels": []}

    def fetch(url, etag=None, last_modified=None, **kw):
        flux["appels"].append(etag)
        return (None, {}) if etag == "v1" else (flux["corps"], {"etag": "v1"})

    monkeypatch.setattr(feed, "fetch", fetch)
    monkeypatch.setattr(caldav_sync, "open_calendar", lambda cfg, mdp: agenda)
    monkeypatch.setattr(state, "state_path", lambda cfg: tmp_path / "state.json")
    chemin = ecrire_config(tmp_path)

    class Monde:
        pass

    m = Monde()
    m.agenda, m.flux, m.chemin, m.etat = agenda, flux, chemin, tmp_path / "state.json"
    m.passage = lambda **kw: cli.cmd_sync(Namespace(config=str(chemin), dry_run=False, force=False, verbose=False, **kw))
    return m


def objets_ecole(agenda):
    return {u for u in agenda.objets if u.endswith("-Index-Education")}


def test_flux_inchange_et_agenda_intact_ne_touche_a_rien(monde, alertes_isolees):
    monde.passage()
    monde.agenda.ecritures = 0
    monde.passage()
    assert monde.agenda.ecritures == 0 and alertes_isolees["bulles"] == []


def test_evenement_efface_a_la_main_est_recree_sans_alerte(monde, alertes_isolees):
    monde.passage()
    complet = objets_ecole(monde.agenda)
    perdu = sorted(complet)[0]
    del monde.agenda.objets[perdu]
    monde.passage()  # l'école n'a rien changé (304), mais l'agenda a perdu un événement
    assert objets_ecole(monde.agenda) == complet
    assert alertes_isolees["bulles"] == []
    assert "perso-1" in monde.agenda.objets
    monde.agenda.ecritures = 0
    monde.passage()  # revenu à la normale : de nouveau rien à faire
    assert monde.agenda.ecritures == 0


def test_evenement_ajoute_a_la_main_par_hpsync_est_retire(monde):
    monde.passage()
    monde.agenda.ajouter_perso("Cours-0-0-Intrus-Index-Education")
    monde.passage()
    assert "Cours-0-0-Intrus-Index-Education" not in monde.agenda.objets
    assert "perso-1" in monde.agenda.objets


def test_ancien_agenda_est_migre_une_fois_sans_alerte(monde, alertes_isolees):
    # état et agenda comme laissés par la version précédente : identifiants d'origine, pas de marqueur
    brut = lire("feed_anonymise.ics")
    anciens = {e.uid_hp: "fp" for e in brut}
    for u in anciens:
        monde.agenda.ajouter_perso(u)
    monde.etat.write_text(json.dumps({"count": len(anciens), "events": anciens, "feed": {}, "config": "x"}))
    monde.passage(notifier=True)
    assert objets_ecole(monde.agenda) == {uid(u) for u in anciens}
    assert not any(u in monde.agenda.objets for u in anciens)
    assert "perso-1" in monde.agenda.objets
    assert alertes_isolees == {"bulles": [], "mails": []}
    assert state.load(monde.etat)["uids"] == parse.VERSION_UID
    monde.agenda.ecritures = 0
    monde.passage()
    assert monde.agenda.ecritures == 0  # une seule fois


def test_vrai_changement_de_l_ecole_alerte_toujours(monde, alertes_isolees, monkeypatch):
    monde.passage()
    # l'école publie un nouvel horaire : son etag change, plus de 304
    nouveau = (FIXTURES / "feed_apres.ics").read_bytes()
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: (nouveau, {"etag": "v2"}))
    monde.passage(notifier=True)
    assert len(alertes_isolees["bulles"]) == 1
    assert any(x.startswith("Ajouté") for x in notify.lire_historique()[0]["lignes"])


def test_erreur_inattendue_est_notee_sans_son_message(tmp_path, monkeypatch):
    from hpsync import log

    monkeypatch.setattr(log, "fichier_erreurs", lambda: tmp_path / "erreur.log")
    lien = "https://secret/?icalsecurise=" + "JETON"  # construit à l'exécution : une ligne de code est écrite telle quelle
    try:
        raise ValueError(lien)
    except ValueError as e:
        chemin = log.crash(e)
    texte = chemin.read_text(encoding="utf-8")
    assert "ValueError" in texte and "JETON" not in texte and "secret" not in texte


def test_cli_en_francais_et_sans_commande(capsys):
    from hpsync import cli

    assert cli.main([]) == 0
    sortie = capsys.readouterr().out
    assert "utilisation :" in sortie and "commandes" in sortie and "hpsync gui" in sortie and "positional" not in sortie
    with pytest.raises(SystemExit) as e:
        cli.main(["inconnue"])
    assert e.value.code == 2
    erreur = capsys.readouterr().err
    assert "erreur : " in erreur and "choix invalide" in erreur and "invalid choice" not in erreur


def test_une_erreur_inattendue_d_une_tache_de_fond_est_journalisee(tmp_path, monkeypatch):
    from hpsync import activite, cli, log

    monkeypatch.setattr(log, "fichier_erreurs", lambda: tmp_path / "erreur.log")
    monkeypatch.setattr(cli.config, "load", lambda chemin=None: (_ for _ in ()).throw(KeyError("x")))
    assert cli.main(["export", "--config", str(tmp_path / "c.toml")]) == 1
    assert activite.lire()["dernier"]["message"] == "erreur inattendue (KeyError)"
    assert (tmp_path / "erreur.log").exists()


def test_ecriture_atomique_ne_laisse_pas_de_fichier_temporaire_en_cas_d_echec(tmp_path, monkeypatch):
    def echec(*a):
        raise OSError("disque plein")

    monkeypatch.setattr(state.os, "replace", echec)
    with pytest.raises(OSError):
        state.write_atomic(tmp_path / "x.json", b"{}")
    assert list(tmp_path.iterdir()) == []


def test_fichier_d_etat_abime_est_ignore_avec_un_avertissement(tmp_path, capsys):
    (tmp_path / "s.json").write_text("{pas du json")
    assert state.load(tmp_path / "s.json") == {}
    assert "illisible" in capsys.readouterr().err
