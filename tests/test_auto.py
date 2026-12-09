import plistlib
from pathlib import Path

import pytest

from hpsync import auto
from hpsync.errors import HpError


@pytest.fixture
def maison(tmp_path, monkeypatch):
    # Windows ignore HOME et XDG_* : on fixe les dossiers directement, sinon les tests écrivent dans le vrai profil
    monkeypatch.setattr(auto, "_fichier_etat", lambda: tmp_path / "donnees" / "auto.json")
    monkeypatch.setattr(auto, "_dossier_systemd", lambda: tmp_path / "config" / "systemd" / "user")
    monkeypatch.setattr(auto, "_plist", lambda: tmp_path / "Library" / "LaunchAgents" / "hpsync.plist")
    monkeypatch.setattr(auto, "_journal", lambda: tmp_path / "donnees" / "auto.log")
    appels = []

    def faux(args, verifier=True):
        appels.append(args)

        class R:
            returncode = 0
            stdout = stderr = ""

        return R()

    monkeypatch.setattr(auto, "executer", faux)
    return appels


@pytest.mark.parametrize("texte,minutes", [("1h", 60), ("6h", 360), ("23H", 1380), ("1j", 1440), ("2d", 2880), (" 12 h ", 720), ("5m", 5), ("30 min", 30), ("59M", 59)])
def test_frequences_valides(texte, minutes):
    assert auto.parse_every(texte) == minutes


@pytest.mark.parametrize("texte", ["", "0h", "24h", "8j", "4m", "0m", "60m", "1m", "abc", "-1h", "1.5h", "5s"])
def test_frequences_refusees(texte):
    with pytest.raises(HpError):
        auto.parse_every(texte)


def test_description():
    assert auto.decrire(5) == "toutes les 5 minutes"
    assert auto.decrire(60) == "toutes les heures"
    assert auto.decrire(360) == "toutes les 6 heures"
    assert auto.decrire(1440) == "tous les jours"
    assert auto.decrire(2880) == "tous les 2 jours"


def test_commande_utilise_le_chemin_absolu(tmp_path):
    cmd = auto.commande("config.toml")
    assert cmd[1:5] == ["-m", "hpsync", "run", "--config"]
    assert Path(cmd[5]).is_absolute()


def test_linux_ecrit_service_et_timer(maison):
    dossier = auto._dossier_systemd()
    auto.linux_activer(["/usr/bin/python3", "-m", "hpsync", "run", "--config", "/home/a b/c%d$.toml"], 360)
    service = (dossier / "hpsync.service").read_text()
    assert 'ExecStart="/usr/bin/python3" "-m" "hpsync" "run" "--config" "/home/a b/c%%d$$.toml"' in service
    timer = (dossier / "hpsync.timer").read_text()
    assert "OnUnitActiveSec=360min" in timer and "WantedBy=timers.target" in timer
    assert ["systemctl", "--user", "enable", "--now", "hpsync.timer"] in maison
    assert auto.linux_existe()


def test_linux_desactiver_supprime_tout(maison):
    auto.linux_activer(["x"], 60)
    auto.linux_desactiver()
    assert not auto.linux_existe()
    assert not (auto._dossier_systemd() / "hpsync.service").exists()
    assert ["systemctl", "--user", "disable", "--now", "hpsync.timer"] in maison


def test_mac_plist(maison, monkeypatch):
    monkeypatch.setattr(auto.os, "getuid", lambda: 501, raising=False)
    auto.mac_activer(["/usr/bin/python3", "-m", "hpsync", "run", "--config", "/x/c.toml"], 120)
    with open(auto._plist(), "rb") as f:
        donnees = plistlib.load(f)
    assert donnees["StartInterval"] == 7200 and donnees["RunAtLoad"] is True
    assert donnees["ProgramArguments"][-1] == "/x/c.toml"
    assert ["launchctl", "bootstrap", "gui/501", str(auto._plist())] in maison
    auto.mac_desactiver()
    assert not auto.mac_existe()


def test_windows_commandes(maison):
    auto.windows_activer(["C:\\Python\\pythonw.exe", "-m", "hpsync", "run", "--config", "C:\\Users\\a b\\c.toml"], 360)
    cmd = maison[-1]
    assert cmd[:2] == ["schtasks", "/create"]
    assert cmd[cmd.index("/sc") + 1] == "HOURLY" and cmd[cmd.index("/mo") + 1] == "6"
    assert '"C:\\Users\\a b\\c.toml"' in cmd[cmd.index("/tr") + 1]
    auto.windows_activer(["x"], 2880)
    assert maison[-1][maison[-1].index("/sc") + 1] == "DAILY" and maison[-1][maison[-1].index("/mo") + 1] == "2"


def test_cinq_minutes_sous_linux_mac_et_windows(maison, monkeypatch):
    assert (5, "Toutes les 5 minutes") in auto.FREQUENCES and auto.FREQUENCES[0][0] == 5
    auto.linux_activer(["x"], 5)
    minuteur = (auto._dossier_systemd() / "hpsync.timer").read_text()
    assert "OnUnitActiveSec=5min" in minuteur and "AccuracySec=15s" in minuteur
    monkeypatch.setattr(auto.os, "getuid", lambda: 501, raising=False)
    auto.mac_activer(["x"], 5)
    with open(auto._plist(), "rb") as f:
        assert plistlib.load(f)["StartInterval"] == 300
    auto.windows_activer(["x"], 5)
    cmd = maison[-1]
    assert cmd[cmd.index("/sc") + 1] == "MINUTE" and cmd[cmd.index("/mo") + 1] == "5"


def test_activer_puis_etat_puis_desactiver(maison, monkeypatch):
    monkeypatch.setattr(auto.sys, "platform", "linux")
    assert auto.etat() is None
    auto.activer("config.toml", 720)
    assert auto.etat() == 720
    auto.desactiver()
    assert auto.etat() is None


def test_systeme_inconnu(monkeypatch):
    monkeypatch.setattr(auto.sys, "platform", "plan9")
    monkeypatch.setattr(auto.os, "name", "posix")
    with pytest.raises(HpError):
        auto.etat()
