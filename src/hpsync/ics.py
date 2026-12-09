import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone

import icalendar as ical

from . import clean, message

PRODID = "-//hpsync//FR"


@dataclass
class Item:
    uid: str
    fp: str
    label: str
    comp: ical.Event
    fiche: dict


def prepare(events, cfg):
    items = []
    for ev in sorted(events, key=lambda e: (e.start.isoformat(), e.uid)):
        titre = clean.title(ev, cfg)
        lieu = clean.location(ev)
        desc = clean.description(ev)
        transp = "TRANSPARENT" if ev.kind == "ferie" else "OPAQUE"

        comp = ical.Event()
        comp.add("uid", ev.uid)
        comp.add("dtstamp", datetime.now(timezone.utc))
        comp.add("dtstart", ev.start)
        if ev.end is not None:
            comp.add("dtend", ev.end)
        comp.add("summary", titre)
        if lieu:
            comp.add("location", lieu)
        if desc:
            comp.add("description", desc)
        comp.add("transp", transp)
        if cfg.color:
            comp.add("color", cfg.color)

        # l'empreinte ignore DTSTAMP, sinon tout changerait à chaque passage
        contenu = [ev.start.isoformat(), ev.end.isoformat() if ev.end else "", titre, lieu, desc, transp, cfg.color]
        fp = hashlib.sha256(json.dumps(contenu).encode()).hexdigest()
        items.append(Item(ev.uid, fp, f"{clean.when(ev.start, cfg.tz)} {titre}", comp, message.fiche_evenement(ev, cfg)))
    return items


def _calendrier():
    cal = ical.Calendar()
    cal.add("prodid", PRODID)
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    return cal


def render(items, cfg):
    cal = _calendrier()
    cal.add("x-wr-calname", cfg.cal_name)
    if cfg.color:
        cal.add("color", cfg.color)
    for it in items:
        cal.add_component(it.comp)
    return cal.to_ical()


def render_one(item):
    cal = _calendrier()
    cal.add_component(item.comp)
    return cal.to_ical().decode("utf-8")
