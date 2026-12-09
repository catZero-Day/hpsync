import json
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

import platformdirs

from . import state
from .errors import HpError

NOM = "hpsync"

MIN_MINUTES = 5  # en dessous, on harcèlerait le serveur de l'école pour rien

FREQUENCES = [
    (5, "Toutes les 5 minutes"),
    (60, "Toutes les heures"),
    (120, "Toutes les 2 heures"),
    (360, "Toutes les 6 heures"),
    (720, "Toutes les 12 heures"),
    (1440, "Une fois par jour"),
]


def parse_every(texte):
    m = re.fullmatch(r"\s*(\d+)\s*(min|m|h|j|d)\s*", texte.lower())
    if not m:
        raise HpError("fréquence invalide, exemples : 5m, 1h, 6h, 1j")
    n, unite = int(m.group(1)), m.group(2)
    if unite in ("m", "min"):
        if not MIN_MINUTES <= n <= 59:
            raise HpError(f"entre {MIN_MINUTES} et 59 minutes (au-delà, comptez en heures)")
        return n
    if n < 1:
        raise HpError("au moins 1h, ou 5 minutes au plus court")
    if unite == "h" and n > 23 or unite != "h" and n > 7:
        raise HpError("entre 1h et 23h, ou entre 1 et 7 jours")
    return n * 60 if unite == "h" else n * 1440


def decrire(minutes):
    if minutes < 60:
        return "toutes les minutes" if minutes == 1 else f"toutes les {minutes} minutes"
    if minutes % 1440 == 0:
        jours = minutes // 1440
        return "tous les jours" if jours == 1 else f"tous les {jours} jours"
    heures = minutes // 60
    return "toutes les heures" if heures == 1 else f"toutes les {heures} heures"


def commande(config_path):
    exe = sys.executable
    if os.name == "nt":
        sans_console = Path(exe).with_name("pythonw.exe")
        if sans_console.exists():
            exe = str(sans_console)
    return [exe, "-m", "hpsync", "run", "--config", str(Path(config_path).resolve())]


def executer(args, verifier=True):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        raise HpError(f"commande introuvable : {args[0]}") from None
    except subprocess.TimeoutExpired:
        raise HpError(f"{args[0]} ne répond pas") from None
    if verifier and r.returncode != 0:
        detail = (r.stderr or r.stdout).strip().splitlines()
        raise HpError(f"{args[0]} a échoué : {detail[0] if detail else r.returncode}")
    return r


def _journal():
    return Path(platformdirs.user_data_dir("hpsync")) / "auto.log"


def _fichier_etat():
    return Path(platformdirs.user_data_dir("hpsync")) / "auto.json"


# Linux : timer systemd de l'utilisateur

def _dossier_systemd():
    return Path(platformdirs.user_config_dir("systemd")) / "user"


def _arg_systemd(a):
    a = a.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{a}"'


def linux_activer(cmd, minutes):
    dossier = _dossier_systemd()
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / f"{NOM}.service").write_text(
        "[Unit]\n"
        "Description=Mise à jour de l'horaire HyperPlanning\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={' '.join(_arg_systemd(a) for a in cmd)}\n",
        encoding="utf-8",
    )
    (dossier / f"{NOM}.timer").write_text(
        "[Unit]\n"
        "Description=Mise à jour régulière de l'horaire HyperPlanning\n\n"
        "[Timer]\n"
        "AccuracySec=15s\n"
        "OnActiveSec=1min\n"
        f"OnUnitActiveSec={minutes}min\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n",
        encoding="utf-8",
    )
    executer(["systemctl", "--user", "daemon-reload"])
    executer(["systemctl", "--user", "enable", "--now", f"{NOM}.timer"])


def linux_desactiver():
    executer(["systemctl", "--user", "disable", "--now", f"{NOM}.timer"], verifier=False)
    for suffixe in ("service", "timer"):
        (_dossier_systemd() / f"{NOM}.{suffixe}").unlink(missing_ok=True)
    executer(["systemctl", "--user", "daemon-reload"], verifier=False)


def linux_existe():
    return (_dossier_systemd() / f"{NOM}.timer").exists()


# macOS : agent launchd

def _plist():
    return Path.home() / "Library" / "LaunchAgents" / f"{NOM}.plist"


def mac_activer(cmd, minutes):
    _journal().parent.mkdir(parents=True, exist_ok=True)
    _plist().parent.mkdir(parents=True, exist_ok=True)
    with open(_plist(), "wb") as f:
        plistlib.dump(
            {
                "Label": NOM,
                "ProgramArguments": cmd,
                "StartInterval": minutes * 60,
                "RunAtLoad": True,
                "StandardOutPath": str(_journal()),
                "StandardErrorPath": str(_journal()),
            },
            f,
        )
    domaine = f"gui/{os.getuid()}"
    executer(["launchctl", "bootout", f"{domaine}/{NOM}"], verifier=False)
    executer(["launchctl", "bootstrap", domaine, str(_plist())])


def mac_desactiver():
    executer(["launchctl", "bootout", f"gui/{os.getuid()}/{NOM}"], verifier=False)
    _plist().unlink(missing_ok=True)


def mac_existe():
    return _plist().exists()


# Windows : planificateur de tâches

def windows_activer(cmd, minutes):
    if minutes < 60:
        planning = ["/sc", "MINUTE", "/mo", str(minutes)]
    elif minutes % 1440 == 0:
        planning = ["/sc", "DAILY", "/mo", str(minutes // 1440)]
    else:
        planning = ["/sc", "HOURLY", "/mo", str(minutes // 60)]
    executer(["schtasks", "/create", "/tn", NOM, "/tr", subprocess.list2cmdline(cmd), *planning, "/f"])


def windows_desactiver():
    executer(["schtasks", "/delete", "/tn", NOM, "/f"], verifier=False)


def windows_existe():
    return executer(["schtasks", "/query", "/tn", NOM], verifier=False).returncode == 0


def _systeme():
    if sys.platform.startswith("linux"):
        return linux_activer, linux_desactiver, linux_existe
    if sys.platform == "darwin":
        return mac_activer, mac_desactiver, mac_existe
    if os.name == "nt":
        return windows_activer, windows_desactiver, windows_existe
    raise HpError("système non pris en charge pour la mise à jour automatique")


def activer(config_path, minutes):
    activer_sys, _, _ = _systeme()
    activer_sys(commande(config_path), minutes)
    state.write_atomic(_fichier_etat(), json.dumps({"minutes": minutes}).encode())


def desactiver():
    _, desactiver_sys, _ = _systeme()
    desactiver_sys()
    _fichier_etat().unlink(missing_ok=True)


def etat():
    """Fréquence en minutes si la tâche est active, sinon None."""
    _, _, existe = _systeme()
    if not existe():
        return None
    try:
        return json.loads(_fichier_etat().read_text(encoding="utf-8"))["minutes"]
    except (OSError, ValueError, KeyError):
        return 0
