import inspect
from urllib.parse import urlparse

import caldav
from icalendar import Calendar

from . import clean, log, message
from .errors import HpError
from .ics import render_one
from .parse import UID_OK

UID_SUFFIXES = ("-Index-Education", "-hpsync")
AIDE_ICLOUD = " : iCloud demande l'adresse mail de l'identifiant Apple et un mot de passe d'application (appleid.apple.com), pas le mot de passe du compte"


def refus(url):
    """L'authentification est refusée. Avec iCloud, la cause la plus fréquente est le mauvais type de mot de passe."""
    hote = urlparse(str(url)).hostname or ""
    return HpError("authentification CalDAV refusée" + (AIDE_ICLOUD if hote == "icloud.com" or hote.endswith(".icloud.com") else ""))


def open_calendar(cfg, password):
    options = {"url": cfg.caldav_url, "username": cfg.username, "password": password, "timeout": 30}
    if "enable_rfc6764" in inspect.signature(caldav.DAVClient.__init__).parameters:
        options["enable_rfc6764"] = False
    try:
        client = caldav.DAVClient(**options)
        cal = client.principal().calendar(name=cfg.calendar)
    except caldav.error.AuthorizationError:
        raise refus(cfg.caldav_url) from None
    except caldav.error.NotFoundError:
        raise HpError(f"agenda introuvable : {cfg.calendar} (créez-le d'abord)") from None
    except Exception as e:
        raise HpError(f"serveur CalDAV : {type(e).__name__}") from None
    if cfg.color:
        _couleur(cal, cfg.color)
    return cal


def _couleur(cal, couleur):
    try:
        from caldav.elements import ical as el

        cal.set_properties([el.CalendarColor(couleur)])
    except Exception:
        log.warn("le serveur n'a pas accepté la couleur de l'agenda")


def _composant(data):
    try:
        return Calendar.from_ical(data).walk("VEVENT")[0]
    except Exception:
        return None


def remote_events(cal):
    distants = {}
    try:
        objets = cal.events()
    except caldav.error.AuthorizationError:
        raise refus(getattr(getattr(cal, "client", None), "url", "")) from None
    except Exception as e:
        raise HpError(f"lecture de l'agenda impossible ({type(e).__name__}), réessayez plus tard") from None
    for obj in objets:
        comp = _composant(obj.data)
        if comp is not None and comp.get("UID"):
            distants[str(comp["UID"])] = obj
    return distants


def ecart(distants, etat):
    """Vrai si l'agenda ne contient plus exactement ce que le dernier passage y a laissé
    (un événement effacé ou ajouté à la main)."""
    presents = {uid for uid in distants if uid.endswith(UID_SUFFIXES)}
    return presents != set(etat.get("events", {}))


def _label_distant(obj, tz):
    comp = _composant(obj.data)
    if comp is None or comp.get("DTSTART") is None:
        return "?"
    return f"{clean.when(comp['DTSTART'].dt, tz)} {comp.get('SUMMARY', '')}"


def _compte(n, singulier, pluriel):
    return f"{n} {singulier if n < 2 else pluriel}"


def sync(cal, items, state, tz, dry_run=False, force=False, distants=None):
    voulus = {}
    for it in items:
        if UID_OK.match(it.uid) and it.uid.endswith(UID_SUFFIXES):
            voulus[it.uid] = it
        else:
            log.debug(f"UID non synchronisé : {it.uid}")
    if not voulus:
        raise HpError("aucun événement à synchroniser, rien n'est modifié")

    avant = state.get("count", 0)
    if avant and len(voulus) < avant / 2 and not force:
        raise HpError(f"{len(voulus)} événements contre {avant} au dernier passage, arrêt (--force pour continuer)")

    distants = distants if distants is not None else remote_events(cal)
    connus = state.get("events", {})
    crees = [it for uid, it in voulus.items() if uid not in distants]
    modifies = [it for uid, it in voulus.items() if uid in distants and connus.get(uid) != it.fp]
    # seuls les UID de l'école sont supprimables, le reste de l'agenda n'est pas touché
    supprimes = [uid for uid in distants if uid.endswith(UID_SUFFIXES) and uid not in voulus]

    # la fiche complète du dernier passage, gardée dans l'état : l'agenda, lui, ne contient que la version nettoyée
    anciennes = state.get("fiches", {})

    def fiche_avant(uid):
        if uid in anciennes:
            return message.nettoyer(anciennes[uid])
        comp = _composant(distants[uid].data)
        return message.fiche(comp, tz) if comp is not None else None

    changes = []
    for it in crees:
        log.info(f"+ {it.label}")
        changes.append(message.ajout(it.fiche))
    for it in modifies:
        log.info(f"~ {it.label}")
        avant = fiche_avant(it.uid)
        changes.append(message.modification(avant, it.fiche) if avant else message.ajout(it.fiche))
    for uid in supprimes:
        log.info(f"- {_label_distant(distants[uid], tz)}")
        avant = fiche_avant(uid)
        if avant:
            changes.append(message.suppression(avant))

    if not dry_run:
        try:
            for it in crees:
                cal.save_event(render_one(it))
            for it in modifies:
                obj = distants[it.uid]
                obj.data = render_one(it)
                obj.save()
            for uid in supprimes:
                distants[uid].delete()
        except Exception as e:
            # rien n'est noté comme fait : au prochain passage, hpsync compare avec l'agenda et reprend où il s'est arrêté
            raise HpError(f"écriture dans l'agenda interrompue ({type(e).__name__}), relancez la mise à jour") from None

    prefixe = "simulation : " if dry_run else ""
    log.info(
        prefixe
        + ", ".join(
            [
                _compte(len(crees), "créé", "créés"),
                _compte(len(modifies), "modifié", "modifiés"),
                _compte(len(supprimes), "supprimé", "supprimés"),
            ]
        )
    )
    return {
        "created": len(crees),
        "updated": len(modifies),
        "deleted": len(supprimes),
        "changes": changes,
        "events": {uid: it.fp for uid, it in voulus.items()},
        "fiches": {uid: it.fiche for uid, it in voulus.items()},
    }

