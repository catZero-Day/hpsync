from argparse import Namespace

import pytest

from hpsync import caldav_sync, cli, feed, state
from hpsync.errors import HpError

from conftest import FIXTURES, FauxAgenda

BASE = """[feed]
url = "https://hp.example.test/ical?icalsecurise=FAUXJETON"
[output]
mode = "sync"
timezone = "UTC"
[caldav]
url = "https://dav.example.test"
username = "etu"
calendar = "Horaire"
password = "mdp-de-test"
[[subjects]]
codes = ["XX-RS102-R102A", "XX-SY102-R102X"]
[filter]
include = {include}
exclude = {exclude}
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    agenda = FauxAgenda()
    brut = (FIXTURES / "feed_anonymise.ics").read_bytes()
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: (brut, {}))
    monkeypatch.setattr(caldav_sync, "open_calendar", lambda cfg, mdp: agenda)
    monkeypatch.setattr(state, "state_path", lambda cfg: tmp_path / "state.json")
    chemin = tmp_path / "config.toml"

    def ecrire(include, exclude):
        chemin.write_text(BASE.format(include=include, exclude=exclude))
        chemin.chmod(0o600)

    def lancer(**kw):
        cli.cmd_sync(Namespace(config=str(chemin), dry_run=False, force=False, verbose=False, **kw))

    return agenda, ecrire, lancer


TOUT = '["XX-PR101-P101", "XX-RS102-R102A", "XX-LG201-AL1", "XX-LG202-NL1", "XX-SM301-S301", "XX-PJ401-J401"]'


def test_sync_complete_puis_rien_a_faire(env):
    agenda, ecrire, lancer = env
    ecrire(TOUT, "[]")
    lancer()
    assert len(agenda.objets) == 10
    agenda.ecritures = 0
    lancer()
    assert agenda.ecritures == 0


def test_changement_de_config_ne_declenche_pas_le_garde_fou(env):
    agenda, ecrire, lancer = env
    ecrire(TOUT, "[]")
    lancer()
    # l'étudiant décoche presque tout : la baisse est voulue, pas une anomalie
    ecrire('["XX-PR101-P101"]', '["XX-RS102-R102A", "XX-LG201-AL1", "XX-LG202-NL1", "XX-SM301-S301", "XX-PJ401-J401"]')
    lancer()
    assert len(agenda.objets) == 4  # 2 séances de Programmation + 2 fériés


def test_sans_nom_d_agenda_refuse(env, tmp_path):
    _, ecrire, lancer = env
    ecrire(TOUT, "[]")
    texte = (tmp_path / "config.toml").read_text().replace('calendar = "Horaire"\n', "")
    (tmp_path / "config.toml").write_text(texte)
    with pytest.raises(HpError, match="agenda"):
        lancer()


def test_chaque_passage_est_note_dans_le_journal_d_activite(env):
    from hpsync import activite

    agenda, ecrire, lancer = env
    ecrire(TOUT, "[]")
    lancer()
    lancer()
    j = activite.lire()
    assert [e["etat"] for e in j["derniers"]] == ["inchange", "premier"]
    assert j["derniers"][1]["crees"] == 10 and j["derniers"][1]["evenements"] == 10 and j["changements"] == 0
    assert j["erreurs"] == 0 and j["total"] == 2


def test_un_echec_est_note_puis_relance_l_erreur(env, tmp_path):
    from hpsync import activite

    _, ecrire, lancer = env
    ecrire(TOUT, "[]")
    texte = (tmp_path / "config.toml").read_text().replace('calendar = "Horaire"\n', "")
    (tmp_path / "config.toml").write_text(texte)
    with pytest.raises(HpError):
        lancer()
    j = activite.lire()
    assert j["erreurs"] == 1 and j["dernier"]["etat"] == "erreur" and "agenda" in j["dernier"]["message"]


def test_une_simulation_n_est_pas_notee(env, tmp_path):
    from hpsync import activite

    _, ecrire, _ = env
    ecrire(TOUT, "[]")
    cli.cmd_sync(Namespace(config=str(tmp_path / "config.toml"), dry_run=True, force=False, verbose=False))
    assert activite.lire()["total"] == 0
