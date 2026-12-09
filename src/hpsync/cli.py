import argparse
import contextlib
import functools
import sys
import time
import traceback

from . import __version__, activite, auto, caldav_sync, clean, config, courses, feed, ics, log, manual, notify, state, verrou
from .errors import HpError
from .parse import VERSION_UID, parse_feed


def signaler_nouvelles(nouvelles, evenements=()):
    for k, nom in nouvelles.items():
        texte = nom if k == nom else f"{k} - {nom}"
        genre = "nouvel événement" if k in evenements else "nouvelle matière"
        log.info(f"{genre} : {texte}, ajoutée")


def charger(cfg, cache=None):
    """Télécharge l'horaire. Renvoie (None, {}) s'il n'a pas changé depuis le dernier passage."""
    cache = cache or {}
    corps, meta = feed.fetch(cfg.url, etag=cache.get("etag"), last_modified=cache.get("last_modified"))
    if corps is None:
        return None, {}
    return parse_feed(corps), meta


def ajouter_manuel(events, cfg):
    """Ajoute les séances saisies à la main."""
    return events + manual.seances(cfg.manual, cfg.tz) if cfg.manual else events


def signaler_chevauchements(events, cfg):
    paires = courses.conflicts(events, cfg)
    if paires:
        log.warn(f"{len(paires)} chevauchement{'s' if len(paires) > 1 else ''} entre vos cours (voir hpsync courses)")


def cmd_courses(args):
    cfg = config.load(args.config)
    events, _ = charger(cfg)
    lignes = courses.inventory(events, cfg)
    events = ajouter_manuel(events, cfg)
    for r in lignes:
        codes = " + ".join(sorted(r["codes"])) or "-"
        prochaine = r["next"].strftime("%d/%m") if r["next"] else "-"
        log.info(f"{r['status']:8} {codes:34} {r['name']}  ({r['count']} {'séance' if r['count'] < 2 else 'séances'}, prochaine {prochaine}{', événement' if r['evenement'] else ''})")
    for groupe in courses.same_name(lignes):
        codes = ", ".join(c for r in groupe for c in sorted(r["codes"]))
        log.info(f"même nom, codes différents : {codes} (à grouper avec [[subjects]])")
    for r in cfg.ignorer:
        n = sum(courses.correspond(e, r, cfg) for e in events if e.kind != "ferie" and not e.manuel)
        portee = f" dans {r['cours']}" if r["cours"] else ""
        sauf = f", sauf si « {r['sauf_si']} »" if r["sauf_si"] else ""
        effet = f"{n} {'séance' if n < 2 else 'séances'}" if n else "aucune séance : règle sans effet"
        log.info(f"ignoré   « {r['mot']} »{portee}{sauf} ({effet})")
    gardes, _ = courses.split(events, cfg)
    for a, b in courses.conflicts(gardes, cfg):
        log.info(f"chevauchement {clean.when(a.start, cfg.tz)} : {a.subject()[1]} / {b.subject()[1]}")


def suivi(mode):
    """Une seule mise à jour à la fois, et chaque passage est noté dans le journal d'activité."""

    def decorateur(fonction):
        @functools.wraps(fonction)
        def enveloppe(args):
            with verrou.exclusif():
                debut = time.monotonic()
                try:
                    resultat = fonction(args)
                except HpError as e:
                    _noter(args, mode, {"etat": "erreur", "message": str(e)}, debut)
                    raise
                except Exception as e:
                    # une tâche de fond n'a pas de console : sans cette ligne, l'échec resterait invisible
                    _noter(args, mode, {"etat": "erreur", "message": f"erreur inattendue ({type(e).__name__})"}, debut)
                    raise
                if isinstance(resultat, dict):
                    _noter(args, mode, resultat, debut)
                    return 0
                return resultat

        return enveloppe

    return decorateur


def _noter(args, mode, resultat, debut):
    if getattr(args, "dry_run", False):
        return
    try:
        activite.enregistrer(mode, {**resultat, "duree": time.monotonic() - debut})
    except OSError:
        log.warn("journal d'activité non enregistré")


@suivi("export")
def cmd_export(args):
    cfg = config.load(args.config)
    events, _ = charger(cfg)
    gardes, nouvelles = courses.split(ajouter_manuel(events, cfg), cfg)
    signaler_nouvelles(nouvelles, courses.evenements(events, cfg))
    signaler_chevauchements(gardes, cfg)
    items = ics.prepare(gardes, cfg)
    for it in items:
        log.debug(f"  {it.label}")
    if args.dry_run:
        log.info(f"simulation : {len(items)} événements seraient écrits dans {cfg.out_file}")
        return None
    state.write_atomic(cfg.out_file, ics.render(items, cfg))
    log.info(f"{len(items)} événements écrits dans {cfg.out_file}")
    return {"etat": "ok", "evenements": len(items)}


@suivi("sync")
def cmd_sync(args):
    cfg = config.load(args.config)
    config.require_sync(cfg)
    chemin = state.state_path(cfg)
    etat = state.load(chemin)

    premiere = not etat.get("events")
    # état d'avant l'anonymisation des identifiants : tout est réécrit une fois, sans alerte
    migration = not premiere and etat.get("uids") != VERSION_UID
    config_changee = etat.get("config") not in (None, cfg.digest)
    # requête conditionnelle seulement si rien n'a bougé depuis le dernier passage
    cache = {}
    if not args.force and not migration and etat.get("config") == cfg.digest:
        cache = etat.get("feed", {})
    events, meta = charger(cfg, cache)

    cal, distants, reparation = None, None, False
    if events is None:
        # l'école n'a rien changé : on vérifie quand même que l'agenda est resté tel que laissé
        cal = caldav_sync.open_calendar(cfg, config.get_password(cfg))
        distants = caldav_sync.remote_events(cal)
        if not caldav_sync.ecart(distants, etat):
            log.info("flux inchangé")
            return {"etat": "inchange", "evenements": len(etat.get("events", {}))}
        log.info("l'agenda a été modifié depuis le dernier passage, remise en ordre")
        reparation = True
        events, meta = charger(cfg)
    if migration:
        log.info("mise à jour de hpsync : identifiants des événements anonymisés, tout est réécrit une fois")

    gardes, nouvelles = courses.split(ajouter_manuel(events, cfg), cfg)
    signaler_nouvelles(nouvelles, courses.evenements(events, cfg))
    signaler_chevauchements(gardes, cfg)
    items = ics.prepare(gardes, cfg)

    cal = cal or caldav_sync.open_calendar(cfg, config.get_password(cfg))
    res = caldav_sync.sync(
        cal, items, etat, cfg.tz, dry_run=args.dry_run, force=args.force or config_changee or migration, distants=distants
    )
    if args.dry_run:
        return None
    state.save(
        chemin,
        {
            "events": res["events"],
            "count": len(res["events"]),
            "feed": meta,
            "config": cfg.digest,
            "uids": VERSION_UID,
            "fiches": res["fiches"],
        },
    )
    # pas de bulle ni de mail quand ce n'est pas l'école qui a changé quelque chose (config, migration,
    # réparation) ni quand l'étudiant lance lui-même depuis la fenêtre : il voit déjà le résultat
    silencieux = config_changee or migration or reparation or not getattr(args, "notifier", True)
    notify.avertir(cfg.notif, res["changes"], premiere, interactif=silencieux)
    rien = not (res["created"] or res["updated"] or res["deleted"])
    etat_final = "premier" if premiere else "repare" if reparation else "migration" if migration else "inchange" if rien else "ok"
    return {"etat": etat_final, "crees": res["created"], "modifies": res["updated"], "supprimes": res["deleted"], "evenements": len(items)}


def cmd_run(args):
    cfg = config.load(args.config)
    return cmd_sync(args) if cfg.mode == "sync" else cmd_export(args)


def cmd_init(args):
    from . import init

    return init.run(args)


def cmd_auto(args):
    if args.action == "status":
        minutes = auto.etat()
        if minutes is None:
            log.info("mise à jour automatique : désactivée")
        else:
            log.info(f"mise à jour automatique : activée, {auto.decrire(minutes) if minutes else 'fréquence inconnue'}")
    elif args.action == "on":
        minutes = auto.parse_every(args.every)
        chemin = args.config or config.default_path()
        config.load(chemin)
        auto.activer(chemin, minutes)
        log.info(f"mise à jour automatique activée, {auto.decrire(minutes)}")
    else:
        auto.desactiver()
        log.info("mise à jour automatique désactivée")


def cmd_gui(args):
    from . import gui

    return gui.run(args)


TRADUCTIONS = (
    ("the following arguments are required: ", "argument manquant : "),
    ("unrecognized arguments: ", "argument inconnu : "),
    ("invalid choice: ", "choix invalide : "),
    ("(choose from ", "(possibles : "),
    ("expected one argument", "une valeur est attendue"),
    ("ambiguous option: ", "option ambiguë : "),
)


def en_francais(message):
    for anglais, francais in TRADUCTIONS:
        message = message.replace(anglais, francais)
    return message


class Parseur(argparse.ArgumentParser):
    """argparse avec ses messages et ses titres en français."""

    def __init__(self, *args, **kwargs):
        aide = kwargs.pop("add_help", True)
        super().__init__(*args, add_help=False, **kwargs)
        self._positionals.title = "arguments"
        self._optionals.title = "options"
        if aide:
            self.add_argument("-h", "--help", action="help", help="affiche cette aide et quitte")

    def format_usage(self):
        return super().format_usage().replace("usage:", "utilisation :", 1)

    def format_help(self):
        return super().format_help().replace("usage:", "utilisation :", 1)

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, f"erreur : {en_francais(message)}\n")


def parser():
    base = Parseur(add_help=False)
    base.add_argument("--config", metavar="FICHIER", help="fichier de config (sinon l'emplacement par défaut)")
    base.add_argument("-v", "--verbose", action="store_true", help="affiche le détail")
    ecrit = Parseur(add_help=False, parents=[base])
    ecrit.add_argument("--dry-run", action="store_true", help="affiche ce qui changerait, n'écrit rien")

    p = Parseur(prog="hpsync", description="Nettoie et synchronise un horaire HyperPlanning.", epilog="Pour commencer : hpsync gui")
    p.add_argument("--version", action="version", version=f"hpsync {__version__}", help="affiche la version et quitte")
    sub = p.add_subparsers(dest="cmd", metavar="commande", title="commandes")

    sub.add_parser("init", parents=[base], help="crée la config").set_defaults(func=cmd_init)
    sub.add_parser("gui", parents=[base], help="ouvre la fenêtre graphique").set_defaults(func=cmd_gui)
    a = sub.add_parser("auto", parents=[base], help="active ou désactive la mise à jour en tâche de fond")
    a.add_argument("action", choices=["on", "off", "status"])
    a.add_argument("--every", default="6h", metavar="DUREE", help="fréquence, par exemple 5m, 1h, 6h, 1j (défaut 6h)")
    a.set_defaults(func=cmd_auto)
    sub.add_parser("courses", parents=[base], help="liste les matières du flux").set_defaults(func=cmd_courses)
    sub.add_parser("export", parents=[ecrit], help="écrit un fichier .ics propre").set_defaults(func=cmd_export)
    for nom, fonction, aide in (
        ("sync", cmd_sync, "synchronise vers l'agenda CalDAV"),
        ("run", cmd_run, "lance le mode choisi dans la config"),
    ):
        s = sub.add_parser(nom, parents=[ecrit], help=aide)
        s.add_argument("--force", action="store_true", help="ignore le garde-fou de chute et le cache du flux")
        s.set_defaults(func=fonction)
    return p


def console_tolerante():
    """Une console Windows en cp1252 ou cp850 ne sait pas écrire tous les caractères : on remplace au lieu de planter."""
    for flux in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):
            flux.reconfigure(errors="replace")


def main(argv=None):
    console_tolerante()
    analyseur = parser()
    args = analyseur.parse_args(argv)
    if args.cmd is None:
        analyseur.print_help()
        return 0
    log.set_verbose(args.verbose)
    try:
        return args.func(args) or 0
    except HpError as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("interrompu", file=sys.stderr)
        return 130
    except Exception as e:
        fichier = log.crash(e)
        print(f"erreur inattendue : {type(e).__name__}" + (f" (détails dans {fichier})" if fichier else ""), file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        return 1
