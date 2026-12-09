"""Les certificats du système pour HTTPS et le mail : un Python sans certificats (python.org sous macOS) doit marcher."""

import ssl
import sys
import urllib.error
import urllib.request

import pytest

from hpsync import feed, maj, notify, tls
from hpsync.errors import HpError

COURRIEL = notify.courriel  # pris à l'import : conftest remplace notify.courriel par un faux pendant les tests
LIEN = "https://hp.example.test/ical?icalsecurise=FAUXJETON"
MAIL = {"mail": True, "smtp_utilisateur": "etu.exemple@gmail.com", "smtp_mot_de_passe": "mdp"}


def test_le_contexte_verifie_le_certificat_et_le_nom_du_serveur():
    ctx = tls.contexte()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2


def test_le_contexte_vient_du_systeme():
    truststore = pytest.importorskip("truststore")
    assert isinstance(tls.contexte(), truststore.SSLContext)


def test_sans_truststore_le_contexte_par_defaut_sert(monkeypatch):
    monkeypatch.setitem(sys.modules, "truststore", None)  # l'import échoue, comme s'il n'était pas installé
    ctx = tls.contexte()
    assert type(ctx) is ssl.SSLContext and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def _certificat_refuse(monkeypatch):
    def ouvrir(self, *args, **kwargs):
        raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed"))

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", ouvrir)


def test_flux_au_certificat_refuse_dit_quoi_verifier_sans_montrer_le_jeton(monkeypatch):
    _certificat_refuse(monkeypatch)
    with pytest.raises(HpError) as e:
        feed.fetch(LIEN)
    assert "certificat du serveur refusé" in str(e.value) and "FAUXJETON" not in str(e.value)


def test_verification_de_version_au_certificat_refuse(monkeypatch):
    _certificat_refuse(monkeypatch)
    with pytest.raises(HpError, match="certificat du serveur refusé"):
        maj.derniere_version()


class SmtpFaux:
    contextes = []
    refuser = False

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self, context=None):
        SmtpFaux.contextes.append(context)
        if SmtpFaux.refuser:
            raise ssl.SSLCertVerificationError(1, "certificate verify failed")

    def login(self, user, mdp):
        pass

    def send_message(self, msg):
        pass


@pytest.fixture
def smtp(monkeypatch):
    SmtpFaux.contextes, SmtpFaux.refuser = [], False
    monkeypatch.setattr(notify.smtplib, "SMTP", SmtpFaux)
    monkeypatch.setattr(notify.keyring, "get_password", lambda *a: None)
    return SmtpFaux


def test_le_mail_utilise_le_contexte_du_systeme(smtp, monkeypatch):
    sentinelle = object()
    monkeypatch.setattr(tls, "contexte", lambda: sentinelle)
    COURRIEL(notify.valider(MAIL), "sujet", ["ligne"])
    assert smtp.contextes == [sentinelle]


def test_mail_au_certificat_refuse_dit_quoi_verifier(smtp):
    smtp.refuser = True
    with pytest.raises(HpError, match="certificat du serveur refusé"):
        COURRIEL(notify.valider(MAIL), "sujet", ["ligne"])
