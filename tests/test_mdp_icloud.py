"""Un mot de passe collé garde souvent un espace invisible ; un refus d'iCloud doit dire quoi vérifier."""

from types import SimpleNamespace

import caldav
import pytest

from hpsync import caldav_sync, config, gui
from hpsync.errors import HpError

from test_gui import LIEN, app  # noqa: F401  (fixture de la fenêtre)

ICLOUD = "https://caldav.icloud.com"
AUTRE = "https://dav.example.test"


def faire_cfg(url):
    return config.from_dict({"feed": {"url": LIEN}, "caldav": {"url": url, "username": "etu@example.test", "calendar": "Horaire"}})


def test_icloud_retire_tous_les_espaces_et_retours_a_la_ligne():
    assert config.nettoyer_mdp(ICLOUD, " abcd-efgh-ijkl-mnop\n") == "abcd-efgh-ijkl-mnop"
    assert config.nettoyer_mdp(ICLOUD, "abcd efgh ijkl mnop") == "abcdefghijklmnop"
    assert config.nettoyer_mdp("https://p12-caldav.icloud.com:443/", "a b") == "ab"


def test_un_autre_serveur_garde_les_espaces_du_milieu():
    assert config.nettoyer_mdp(AUTRE, "  un mot de passe \r\n") == "un mot de passe"
    assert config.nettoyer_mdp("https://notre-icloud.com.example.test", "a b") == "a b"  # pas iCloud


def test_un_mot_de_passe_deja_range_avec_un_espace_est_nettoye_a_la_lecture(monkeypatch):
    monkeypatch.setattr(config.keyring, "get_password", lambda service, compte: "abcd-efgh-ijkl-mnop \n")
    assert config.get_password(faire_cfg(ICLOUD)) == "abcd-efgh-ijkl-mnop"


def test_un_mot_de_passe_fait_d_espaces_compte_comme_absent(monkeypatch):
    monkeypatch.setattr(config.keyring, "get_password", lambda service, compte: " \n")
    with pytest.raises(HpError, match="aucun mot de passe"):
        config.get_password(faire_cfg(ICLOUD))


@pytest.mark.parametrize(("cible", "saisi", "attendu"), [("apple", " abcd efgh-ijkl-mnop\n", "abcdefgh-ijkl-mnop"), ("caldav", "  mot de passe\n", "mot de passe")])
def test_la_fenetre_range_le_mot_de_passe_nettoye(app, monkeypatch, cible, saisi, attendu):  # noqa: F811
    rangé = {}
    monkeypatch.setattr(config, "store_password", lambda cfg, mdp: rangé.update(mdp=mdp))
    gui.charger_flux(app, LIEN)
    gui.choisir_cours(app, [])
    dav = {"username": "etu@example.test", "calendar": "Horaire", "password": saisi, "url": AUTRE}
    gui.enregistrer_agenda(app, {"cible": cible, "caldav": dav})
    assert rangé == {"mdp": attendu}


def _faux_client(monkeypatch):
    class Refuse:
        def __init__(self, **options):
            pass

        def principal(self):
            raise caldav.error.AuthorizationError()

    monkeypatch.setattr(caldav_sync.caldav, "DAVClient", Refuse)


def test_icloud_refuse_dit_quoi_verifier(monkeypatch):
    _faux_client(monkeypatch)
    with pytest.raises(HpError) as e:
        caldav_sync.open_calendar(faire_cfg(ICLOUD), "x")
    assert "authentification CalDAV refusée" in str(e.value)
    assert "mot de passe d'application" in str(e.value) and "appleid.apple.com" in str(e.value)


def test_un_autre_serveur_refuse_garde_le_message_court(monkeypatch):
    _faux_client(monkeypatch)
    with pytest.raises(HpError) as e:
        caldav_sync.open_calendar(faire_cfg(AUTRE), "x")
    assert str(e.value) == "authentification CalDAV refusée"


def test_refus_a_la_lecture_de_l_agenda_icloud(monkeypatch):
    def events():
        raise caldav.error.AuthorizationError()

    agenda = SimpleNamespace(events=events, client=SimpleNamespace(url=ICLOUD + "/"))
    with pytest.raises(HpError, match="mot de passe d'application"):
        caldav_sync.remote_events(agenda)
    sans_client = SimpleNamespace(events=events)
    with pytest.raises(HpError) as e:
        caldav_sync.remote_events(sans_client)
    assert str(e.value) == "authentification CalDAV refusée"
