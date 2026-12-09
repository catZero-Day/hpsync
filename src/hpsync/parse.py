import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime

from icalendar import Calendar

from . import log
from .errors import HpError

UID_OK = re.compile(r"^[A-Za-z0-9._-]{1,200}$")
UID_MAX = 500
VERSION_UID = 1  # change si le calcul des identifiants change : l'état de la synchro s'en souvient


def anonymiser(uid_hp):
    """Identifiant stable et sans le nom de l'étudiant, qui figure dans celui d'HyperPlanning.

    Le suffixe reste celui d'Index Education : c'est lui qui limite ce que la synchro peut supprimer."""
    return "hp-" + hashlib.sha256(uid_hp.encode("utf-8")).hexdigest()[:32] + "-Index-Education"
LIGNE = re.compile(r"^(.{1,40}?)\s:(?:\s+(.*))?$")
MATIERE = re.compile(r"^(\S+)\s+-\s+(.+)$")


def plain(s):
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).casefold()


@dataclass
class Event:
    uid: str
    start: date
    end: date | None
    summary: str
    location: str
    fields: dict
    uid_hp: str = ""  # identifiant d'origine, gardé en mémoire seulement, jamais écrit

    @property
    def allday(self):
        return not isinstance(self.start, datetime)

    @property
    def manuel(self):
        return bool(self.fields.get("manuel"))

    @property
    def kind(self):
        if self.allday and not self.fields.get("matiere"):
            return "ferie"
        return "cours"

    def subject(self):
        brut = self.fields.get("matiere", "").strip()
        m = MATIERE.match(brut)
        if m and any(c.isdigit() for c in m.group(1)):
            return m.group(1), m.group(2).strip()
        return None, brut or self.summary.strip()


def parse_description(texte):
    champs, dernier = {}, None
    for ligne in texte.splitlines():
        m = LIGNE.match(ligne.strip())
        if m:
            dernier = plain(m.group(1)).replace("(s)", "").strip()
            champs[dernier] = (m.group(2) or "").strip()
        elif dernier and ligne.strip():
            champs[dernier] += " " + ligne.strip()
    return champs


def parse_feed(raw):
    if not raw.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"BEGIN:VCALENDAR"):
        raise HpError("la réponse n'est pas un fichier iCal (lien périmé ?)")
    try:
        cal = Calendar.from_ical(raw)
    except Exception:
        raise HpError("flux iCal illisible") from None

    events = {}
    for comp in cal.walk("VEVENT"):
        uid_hp = str(comp.get("UID", "")).strip()
        debut = comp.get("DTSTART")
        if debut is None or not uid_hp or len(uid_hp) > UID_MAX:
            log.debug("événement ignoré (UID ou début invalide)")
            continue
        uid = anonymiser(uid_hp)
        fin = comp.get("DTEND")
        events[uid] = Event(
            uid=uid,
            uid_hp=uid_hp,
            start=debut.dt,
            end=fin.dt if fin is not None else None,
            summary=str(comp.get("SUMMARY", "")),
            location=str(comp.get("LOCATION", "")),
            fields=parse_description(str(comp.get("DESCRIPTION", ""))),
        )
    if not events:
        raise HpError("flux vide, rien n'est modifié")
    return list(events.values())
