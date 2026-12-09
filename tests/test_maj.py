"""Mise à jour : lecture de la dernière version sur GitHub (contre un serveur local) et installation (sans vrai pip)."""

import http.server
import json
import subprocess
import threading
from types import SimpleNamespace

import pytest

from hpsync import maj
from hpsync.errors import HpError


@pytest.fixture
def github(monkeypatch):
    reponse = {"code": 200, "corps": b""}

    class Gestionnaire(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(reponse["code"])
            self.send_header("Content-Length", str(len(reponse["corps"])))
            self.end_headers()
            self.wfile.write(reponse["corps"])

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Gestionnaire)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(maj, "API", f"http://127.0.0.1:{srv.server_port}/latest")
    yield reponse
    srv.shutdown()


def test_numeros_de_version():
    assert maj.numero("v1.2.3") == (1, 2, 3) and maj.numero("1.10.0") == (1, 10, 0)
    assert maj.numero("1.2") is None and maj.numero("v1.2.3; rm -rf") is None and maj.numero("../x") is None
    assert maj.plus_recente("1.0.0", "v1.0.1") and maj.plus_recente("1.9.0", "1.10.0")
    assert not maj.plus_recente("1.0.0", "1.0.0") and not maj.plus_recente("1.1.0", "1.0.9") and not maj.plus_recente("1.0.0", "n'importe quoi")


def test_derniere_version_lue_sur_github(github):
    github["corps"] = json.dumps({"tag_name": "v1.2.0", "name": "x"}).encode()
    assert maj.derniere_version() == "v1.2.0"


@pytest.mark.parametrize(
    "code,corps,attendu",
    [
        (404, b"{}", "aucune version"),
        (403, b"{}", "limite"),
        (500, b"{}", "500"),
        (200, b"pas du json", "illisible"),
        (200, b'{"autre": 1}', "illisible"),
        (200, b'{"tag_name": "v1.0.0/../../evil"}', "inattendu"),
        (200, b'{"tag_name": 5}', "inattendu"),
    ],
)
def test_reponses_anormales_donnent_une_erreur_claire(github, code, corps, attendu):
    github.update(code=code, corps=corps)
    with pytest.raises(HpError, match=attendu):
        maj.derniere_version()


def test_github_injoignable(monkeypatch):
    monkeypatch.setattr(maj, "API", "http://127.0.0.1:9/latest")
    with pytest.raises(HpError, match="injoignable"):
        maj.derniere_version(timeout=2)


def test_adresse_de_telechargement_refuse_tout_sauf_un_numero():
    assert maj.adresse("v1.0.1") == "https://github.com/catZero-Day/hpsync/archive/refs/tags/v1.0.1.zip"
    with pytest.raises(HpError):
        maj.adresse("main")


def test_installation_refusee_hors_du_script_d_installation(monkeypatch):
    monkeypatch.setattr(maj, "installation_geree", lambda: False)
    with pytest.raises(HpError, match="script d'installation"):
        maj.installer("v1.0.1")


def test_installation_lance_pip_puis_relit_la_version(monkeypatch):
    monkeypatch.setattr(maj, "installation_geree", lambda: True)
    appels = []

    def faux(args, timeout):
        appels.append(args)
        if "pip" in args:
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="1.0.1\n", stderr="")

    monkeypatch.setattr(maj, "_lancer", faux)
    assert maj.installer("v1.0.1") == "1.0.1"
    pip = appels[0]
    assert pip[1:4] == ["-m", "pip", "install"] and pip[-1] == "https://github.com/catZero-Day/hpsync/archive/refs/tags/v1.0.1.zip"


def test_pip_qui_echoue_ou_version_inattendue_donne_une_erreur(monkeypatch):
    monkeypatch.setattr(maj, "installation_geree", lambda: True)
    monkeypatch.setattr(maj, "_lancer", lambda a, t: SimpleNamespace(returncode=1, stdout="", stderr="ERROR: Could not find\nERROR: pas de réseau"))
    with pytest.raises(HpError, match="installation échouée : ERROR: pas de réseau"):
        maj.installer("v1.0.1")
    reponses = iter([SimpleNamespace(returncode=0, stdout="", stderr=""), SimpleNamespace(returncode=0, stdout="1.0.0\n", stderr="")])
    monkeypatch.setattr(maj, "_lancer", lambda a, t: next(reponses))
    with pytest.raises(HpError, match="pas détectée"):
        maj.installer("v1.0.1")


def test_pip_trop_long(monkeypatch):
    monkeypatch.setattr(maj, "installation_geree", lambda: True)

    def trop_long(args, timeout):
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(maj, "_lancer", trop_long)
    with pytest.raises(HpError, match="trop longue"):
        maj.installer("v1.0.1")


def test_installation_geree_selon_le_dossier(monkeypatch):
    monkeypatch.setattr(maj.sys, "prefix", "/home/a/.local/share/hpsync-app")
    assert maj.installation_geree()
    monkeypatch.setattr(maj.sys, "prefix", "/home/a/projets/hpsync/.venv")
    assert not maj.installation_geree()
