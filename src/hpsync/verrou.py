import contextlib
import os
from pathlib import Path

import platformdirs

from .errors import HpError


def chemin_verrou():
    return Path(platformdirs.user_data_dir("hpsync")) / "hpsync.lock"


@contextlib.contextmanager
def exclusif():
    """Une seule mise à jour à la fois : la fenêtre et la tâche de fond ne se marchent pas dessus.

    Le verrou est libéré à la fermeture du fichier, donc aussi si le programme plante."""
    chemin = chemin_verrou()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fichier = os.fdopen(os.open(chemin, os.O_RDWR | os.O_CREAT, 0o600), "r+b")
    try:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fichier.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fichier.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise HpError("une mise à jour est déjà en cours, réessayez dans un instant") from None
        yield
    finally:
        fichier.close()
