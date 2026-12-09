import keyring.errors
import pytest

from hpsync import config, notify, secret

VERIFIER = secret.verifier_trousseau  # la vraie fonction, avant la fixture automatique


def faux_backend(module, nom):
    return type(nom, (), {"__module__": module})()


def installer(monkeypatch, backend):
    monkeypatch.setattr(secret.keyring, "get_keyring", lambda: backend)


@pytest.mark.parametrize(
    "module, nom",
    [
        ("keyring.backends.SecretService", "Keyring"),
        ("keyring.backends.macOS", "Keyring"),
        ("keyring.backends.Windows", "WinVaultKeyring"),
        ("keyring.backends.kwallet", "DBusKeyring"),
    ],
)
def test_trousseaux_du_systeme_acceptes(monkeypatch, module, nom):
    installer(monkeypatch, faux_backend(module, nom))
    VERIFIER()


@pytest.mark.parametrize(
    "module, nom",
    [
        ("keyrings.alt.file", "PlaintextKeyring"),
        ("keyrings.alt.file", "EncryptedKeyring"),
        ("keyring.backends.fail", "Keyring"),
        ("keyring.backends.null", "Keyring"),
    ],
)
def test_trousseaux_non_surs_refuses(monkeypatch, module, nom):
    installer(monkeypatch, faux_backend(module, nom))
    with pytest.raises(keyring.errors.KeyringError):
        VERIFIER()


def test_chainer_on_regarde_le_premier_backend_utilisable(monkeypatch):
    chaine = type("ChainerBackend", (), {"__module__": "keyring.backends.chainer", "backends": [faux_backend("keyrings.alt.file", "PlaintextKeyring")]})()
    installer(monkeypatch, chaine)
    with pytest.raises(keyring.errors.KeyringError):
        VERIFIER()
    chaine.backends = [faux_backend("keyring.backends.SecretService", "Keyring"), faux_backend("keyrings.alt.file", "PlaintextKeyring")]
    VERIFIER()


def test_trousseau_qui_plante_est_refuse(monkeypatch):
    def boum():
        raise RuntimeError("dbus")

    monkeypatch.setattr(secret.keyring, "get_keyring", boum)
    with pytest.raises(keyring.errors.KeyringError):
        VERIFIER()


def test_rien_n_est_range_si_le_trousseau_est_refuse(monkeypatch):
    rangé = []
    installer(monkeypatch, faux_backend("keyrings.alt.file", "PlaintextKeyring"))
    monkeypatch.setattr(secret, "verifier_trousseau", VERIFIER)
    monkeypatch.setattr(secret.keyring, "set_password", lambda *a: rangé.append(a))
    with pytest.raises(keyring.errors.KeyringError):
        notify.stocker_mot_de_passe(notify.valider({"mail": True, "smtp_utilisateur": "e.t@gmail.com"}), "mdp")
    with pytest.raises(keyring.errors.KeyringError):
        config.store_password(config.from_dict({"feeds": [{"url": "https://h.example.test/x"}], "caldav": {"url": "https://d.example.test", "username": "u", "calendar": "c"}}), "mdp")
    assert rangé == []
