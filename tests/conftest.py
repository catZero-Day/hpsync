from pathlib import Path

import pytest
from icalendar import Calendar

from hpsync import config
from hpsync.parse import anonymiser, parse_feed

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def alertes_isolees(tmp_path, monkeypatch):
    """Aucun test ne touche au vrai historique ni n'envoie de vraie bulle ou de vrai mail."""
    from hpsync import activite, notify, secret, verrou

    monkeypatch.setattr(activite, "fichier", lambda: tmp_path / "activite.json")
    monkeypatch.setattr(verrou, "chemin_verrou", lambda: tmp_path / "hpsync.lock")
    monkeypatch.setattr(secret, "verifier_trousseau", lambda: None)  # le vrai contrôle a ses propres tests
    envoyes = {"bulles": [], "mails": []}
    monkeypatch.setattr(notify, "_fichier_historique", lambda: tmp_path / "historique.json")
    monkeypatch.setattr(notify, "bulle", lambda titre, texte, son=True: envoyes["bulles"].append((titre, texte)))
    monkeypatch.setattr(notify, "courriel", lambda notif, sujet, lignes, mdp="": envoyes["mails"].append((sujet, list(lignes))))
    return envoyes


def uid(brut):
    """Identifiant écrit pour un identifiant HyperPlanning donné."""
    return anonymiser(brut)


def lire(nom):
    return parse_feed((FIXTURES / nom).read_bytes())


@pytest.fixture
def avant():
    return lire("feed_anonymise.ics")


@pytest.fixture
def apres():
    return lire("feed_apres.ics")


def faire_cfg(**extra):
    data = {
        "feed": {"url": "https://hp.example.test/ical?icalsecurise=FAUXJETON"},
        "output": {"timezone": "UTC"},
        "caldav": {"url": "https://dav.example.test", "username": "etu", "calendar": "Horaire"},
        "subjects": [{"codes": ["XX-RS102-R102A", "XX-SY102-R102X"], "name": "Réseaux avancés"}],
        "names": {"XX-PR101-P101": "Programmation"},
        "filter": {"exclude": ["XX-LG201-AL1", "XX-LG202-NL1"], "labo_minutes": 240},  # le produit, lui, ne repère aucun labo par défaut
    }
    for section, valeurs in extra.items():
        if isinstance(valeurs, dict):
            data.setdefault(section, {}).update(valeurs)
        else:
            data[section] = valeurs
    return config.from_dict(data)


@pytest.fixture
def cfg():
    return faire_cfg()


class FauxEvenement:
    def __init__(self, cal, data):
        self.cal = cal
        self.data = data

    def save(self):
        self.cal.objets[uid_de(self.data)] = self

    def delete(self):
        del self.cal.objets[uid_de(self.data)]


def uid_de(data):
    return str(Calendar.from_ical(data).walk("VEVENT")[0]["UID"])


class FauxAgenda:
    """Agenda CalDAV en mémoire, avec les seules méthodes utilisées par hpsync."""

    def __init__(self):
        self.objets = {}
        self.ecritures = 0

    def events(self):
        return list(self.objets.values())

    def save_event(self, data):
        self.ecritures += 1
        self.objets[uid_de(data)] = FauxEvenement(self, data)

    def ajouter_perso(self, uid):
        data = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//perso//\r\nBEGIN:VEVENT\r\n"
            f"UID:{uid}\r\nDTSTART:20261212T100000Z\r\nSUMMARY:Dentiste\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        self.objets[uid] = FauxEvenement(self, data)


@pytest.fixture
def agenda():
    return FauxAgenda()
