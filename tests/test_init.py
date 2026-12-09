"""L'assistant en ligne de commande (hpsync init), avec des réponses saisies à la place de l'utilisateur."""

from argparse import Namespace

import pytest

from hpsync import cli, config, init, parse
from hpsync.errors import HpError

from conftest import FIXTURES


@pytest.fixture
def assistant(monkeypatch, tmp_path):
    events = parse.parse_feed((FIXTURES / "feed_anonymise.ics").read_bytes())
    monkeypatch.setattr(cli, "charger", lambda cfg, cache=None: (events, {}))
    sortie = {}

    def lancer(reponses, secrets=("https://hp.invalid/edt?icalsecurise=FAUX",)):
        saisies, mots = iter(reponses), iter(secrets)
        monkeypatch.setattr("builtins.input", lambda _="": next(saisies))
        monkeypatch.setattr(init.getpass, "getpass", lambda _="": next(mots))
        chemin = tmp_path / "config.toml"
        sortie["code"] = init.run(Namespace(config=str(chemin)))
        return chemin

    return lancer, sortie


def test_init_export_ecrit_une_config_valide_avec_un_chemin_complet(assistant, tmp_path):
    lancer, _ = assistant
    # aucun numéro décoché, aucun reclassement, mode export, nom de fichier relatif, pas de couleur
    chemin = lancer(["", "", "export", "mon horaire.ics", ""])
    cfg = config.load(chemin)
    assert cfg.mode == "export" and cfg.include
    assert cfg.out_file.endswith("mon horaire.ics") and (cfg.out_file.startswith("/") or ":" in cfg.out_file[:3])


def test_init_decocher_un_numero_exclut_la_matiere(assistant):
    lancer, _ = assistant
    chemin = lancer(["1", "", "export", "", ""])
    cfg = config.load(chemin)
    assert len(cfg.exclude) == 1


def test_init_refuse_un_mode_inconnu(assistant):
    lancer, _ = assistant
    with pytest.raises(HpError, match="mode inconnu"):
        lancer(["", "", "ftp"])


def test_init_ne_remplace_pas_une_config_existante_sans_accord(assistant, tmp_path):
    lancer, sortie = assistant
    (tmp_path / "config.toml").write_text("existante")
    lancer(["n"])
    assert sortie["code"] == 1 and (tmp_path / "config.toml").read_text() == "existante"
