"""Le téléchargement du flux contre un vrai petit serveur local : réponses normales, 304, erreurs, gros flux, redirections."""

import http.server
import threading

import pytest

from hpsync import feed
from hpsync.errors import HpError


@pytest.fixture
def serveur():
    reponses = {}

    class Gestionnaire(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            code, entetes, corps = reponses.get(self.path, (404, {}, b""))
            if self.headers.get("If-None-Match") == "v1" and self.path == "/edt":
                code, corps = 304, b""
            self.send_response(code)
            for k, v in entetes.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Gestionnaire)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", reponses
    srv.shutdown()


def test_telechargement_normal_renvoie_le_corps_et_les_en_tetes_de_cache(serveur):
    url, reponses = serveur
    reponses["/edt"] = (200, {"ETag": "v1", "Last-Modified": "Mon, 07 Dec 2026 10:00:00 GMT"}, b"BEGIN:VCALENDAR")
    corps, meta = feed.fetch(url + "/edt")
    assert corps == b"BEGIN:VCALENDAR" and meta["etag"] == "v1" and meta["last_modified"].startswith("Mon")


def test_flux_inchange_donne_none_sans_telecharger(serveur):
    url, reponses = serveur
    reponses["/edt"] = (200, {"ETag": "v1"}, b"BEGIN:VCALENDAR")
    assert feed.fetch(url + "/edt", etag="v1") == (None, {})


def test_erreur_du_serveur_ne_montre_pas_le_jeton(serveur):
    url, _ = serveur
    with pytest.raises(HpError) as e:
        feed.fetch(url + "/absent?icalsecurise=JETON")
    assert "404" in str(e.value) and "JETON" not in str(e.value)


def test_flux_trop_gros_est_refuse(serveur, monkeypatch):
    url, reponses = serveur
    monkeypatch.setattr(feed, "MAX_BYTES", 100)
    reponses["/gros"] = (200, {}, b"x" * 500)
    with pytest.raises(HpError, match="trop gros"):
        feed.fetch(url + "/gros")


def test_redirection_vers_un_autre_hote_est_refusee(serveur):
    url, reponses = serveur
    reponses["/vers-ailleurs"] = (302, {"Location": "https://autre.invalid/x"}, b"")
    with pytest.raises(HpError, match="redirection"):
        feed.fetch(url + "/vers-ailleurs")


def test_lien_http_est_accepte_et_une_redirection_http_vers_http_aussi(serveur, capsys):
    url, reponses = serveur
    reponses["/vers-edt"] = (302, {"Location": url + "/edt"}, b"")
    reponses["/edt"] = (200, {}, b"BEGIN:VCALENDAR")
    corps, _ = feed.fetch(url + "/vers-edt")
    assert corps == b"BEGIN:VCALENDAR"
    assert "sans chiffrement" in capsys.readouterr().err  # https essayé d'abord, refusé, repli en http signalé


def test_lien_http_essaie_https_d_abord(monkeypatch):
    essais = []

    def faux(url, etag, last_modified, timeout):
        essais.append(url)
        return b"ok", {}

    monkeypatch.setattr(feed, "_telecharger", faux)
    assert feed.fetch("http://hp.invalid/edt?icalsecurise=X") == (b"ok", {})
    assert essais == ["https://hp.invalid/edt?icalsecurise=X"]


def test_une_redirection_de_https_vers_http_est_refusee():
    gestionnaire = feed._MemeHote()
    requete = feed.urllib.request.Request("https://hp.invalid/a")
    with pytest.raises(HpError, match="redirection"):
        gestionnaire.redirect_request(requete, None, 302, "Found", {}, "http://hp.invalid/b")


def test_serveur_injoignable_donne_une_erreur_claire_sans_jeton():
    with pytest.raises(HpError) as e:
        feed.fetch("http://127.0.0.1:9/edt?icalsecurise=JETON", timeout=2)
    assert "injoignable" in str(e.value) and "JETON" not in str(e.value)
