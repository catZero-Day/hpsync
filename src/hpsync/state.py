import hashlib
import json
import os
import tempfile
from pathlib import Path

import platformdirs

from . import log


def state_path(cfg):
    cle = f"{cfg.caldav_url}\n{cfg.calendar}".encode()
    nom = f"state-{hashlib.sha256(cle).hexdigest()[:12]}.json"
    return Path(platformdirs.user_data_dir("hpsync")) / nom


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warn(f"fichier d'état illisible, ignoré : {path}")
        return {}


def write_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save(path, state):
    write_atomic(path, json.dumps(state, indent=1, sort_keys=True).encode())
