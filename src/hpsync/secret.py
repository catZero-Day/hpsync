import keyring
import keyring.errors

# Un trousseau qui range les mots de passe en clair dans un fichier n'est pas un trousseau.
SUSPECTS = ("keyrings.alt", "plaintext", "uncrypted", ".fail.", ".null.")


def verifier_trousseau():
    """Refuse de ranger un mot de passe dans un trousseau absent ou non chiffré."""
    try:
        actif = keyring.get_keyring()
        candidats = getattr(actif, "backends", None)
        if candidats:
            actif = list(candidats)[0]
    except Exception:
        raise keyring.errors.KeyringError("trousseau indisponible") from None
    nom = f".{type(actif).__module__}.{type(actif).__name__}.".lower()
    if any(m in nom for m in SUSPECTS):
        raise keyring.errors.KeyringError("trousseau non chiffré")


def ranger(service, compte, mot_de_passe):
    verifier_trousseau()
    keyring.set_password(service, compte, mot_de_passe)
