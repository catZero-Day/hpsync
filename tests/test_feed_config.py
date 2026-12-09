import os

import pytest

from hpsync import config, feed
from hpsync.errors import HpError


def test_jeton_masque():
    url = "https://hp.example.test/Telechargements/Edt.ics?version=1&icalsecurise=SECRETJETON"
    assert feed.masked(url) == "https://hp.example.test/Telechargements/Edt.ics"


def test_erreur_reseau_ne_contient_pas_le_jeton():
    with pytest.raises(HpError) as e:
        feed.fetch("https://127.0.0.1:1/edt.ics?icalsecurise=SECRETJETON", timeout=2)
    assert "SECRETJETON" not in str(e.value)
    assert e.value.__cause__ is None


def test_lien_http_accepte_mais_pas_les_autres_schemas():
    assert config.from_dict({"feed": {"url": "http://hp.example.test/x"}}).url.startswith("http://")
    for mauvais in ("ftp://hp.example.test/x", "file:///etc/passwd", "hp.example.test/x", ""):
        with pytest.raises(HpError):
            config.from_dict({"feed": {"url": mauvais}})


def test_sync_sans_nom_d_agenda_refuse():
    cfg = config.from_dict({"feed": {"url": "https://hp.example.test/x"}, "caldav": {"url": "https://d.example.test", "username": "u"}})
    with pytest.raises(HpError, match="agenda"):
        config.require_sync(cfg)


def test_code_classe_inclus_et_exclu_refuse():
    with pytest.raises(HpError):
        config.from_dict({"feed": {"url": "https://h.example.test/x"}, "filter": {"include": ["A"], "exclude": ["A"]}})


def test_dump_puis_relecture():
    data = {
        "feed": {"url": "https://h.example.test/x?a=b"},
        "output": {"mode": "export", "file": "horaire.ics"},
        "names": {"XX-AA1-B1": "Réseaux \"avancés\""},
        "subjects": [{"codes": ["XX-AA1-B1", "XX-AA1-B2"]}],
        "filter": {"include": ["XX-AA1-B1"], "exclude": []},
    }
    import tomllib

    assert tomllib.loads(config.dump(data)) == {k: v for k, v in data.items() if v != {"exclude": []}} | {"filter": {"include": ["XX-AA1-B1"], "exclude": []}}


def test_ancien_format_a_un_seul_bloc_feeds_reste_lisible():
    cfg = config.from_dict({"feeds": [{"url": "https://h.example.test/x", "label": "Année 3"}]})
    assert cfg.url == "https://h.example.test/x"
    # réécrit au nouveau format, sans nom d'horaire
    assert "[feed]" in config.dump({"feeds": [{"url": "https://h.example.test/x", "label": "Année 3"}]})
    assert "feeds" not in config.dump({"feeds": [{"url": "https://h.example.test/x"}]})


def test_plusieurs_horaires_refuses_avec_un_message_clair():
    with pytest.raises(HpError, match="un seul horaire"):
        config.from_dict({"feeds": [{"url": "https://h.example.test/x"}, {"url": "https://h.example.test/y"}]})


def test_l_empreinte_ne_change_pas_entre_ancien_et_nouveau_format(tmp_path):
    a, b = tmp_path / "a.toml", tmp_path / "b.toml"
    a.write_text('[[feeds]]\nurl = "https://h.example.test/x"\n')
    b.write_text('[feed]\nurl = "https://h.example.test/x"\n')
    for f in (a, b):
        f.chmod(0o600)
    assert config.load(a).digest == config.load(b).digest


@pytest.mark.skipif(os.name != "posix", reason="droits Unix")
def test_avertissement_droits(tmp_path, capsys):
    f = tmp_path / "c.toml"
    f.write_text('[feed]\nurl = "https://h.example.test/x"\n')
    f.chmod(0o644)
    config.load(f)
    assert "chmod 600" in capsys.readouterr().err
    f.chmod(0o600)
    config.load(f)
    assert capsys.readouterr().err == ""
