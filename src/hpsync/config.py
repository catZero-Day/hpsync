import hashlib
import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import keyring
import keyring.errors
import platformdirs

from . import apparence, log, manual, notify, secret
from .errors import HpError

SERVICE = "hpsync"


@dataclass
class Config:
    url: str
    mode: str = "export"
    out_file: str = "horaire.ics"
    cal_name: str = "Horaire"
    color: str = ""
    tz: ZoneInfo | None = None
    caldav_url: str = ""
    username: str = ""
    calendar: str = ""
    password: str = ""
    digest: str = ""
    group_of: dict = field(default_factory=dict)
    rename: dict = field(default_factory=dict)
    include: set = field(default_factory=set)
    exclude: set = field(default_factory=set)
    as_event: set = field(default_factory=set)  # matières que l'étudiant range parmi les événements
    as_course: set = field(default_factory=set)  # matières sans code que l'étudiant range parmi les cours
    no_labs: set = field(default_factory=set)  # cours où aucune séance n'est comptée comme laboratoire
    labo_minutes: int = 0  # durée d'un laboratoire, 0 (par défaut) = aucune séance n'est comptée comme laboratoire
    manual: list = field(default_factory=list)
    ignorer: list = field(default_factory=list)  # règles : séances à ignorer selon un mot (un groupe, par exemple)
    theme: str = "systeme"  # apparence de la fenêtre : systeme, clair ou sombre
    notif: dict = field(default_factory=dict)


MAX_REGLES = 100
MAX_MOT = 60


def regles_ignorer(brut, group_of=None):
    """Les règles [[ignorer]] : un mot, un cours (facultatif) et un mot qui garde la séance malgré tout (facultatif)."""
    if not isinstance(brut, list) or len(brut) > MAX_REGLES:
        raise HpError("ignorer : liste invalide ou trop longue")
    group_of = group_of or {}
    regles = []
    for r in brut:
        if not isinstance(r, dict):
            raise HpError("ignorer : chaque règle doit avoir un mot")
        mot = str(r.get("mot", "")).strip()
        if not mot:
            raise HpError("ignorer : le mot est obligatoire")
        sauf = str(r.get("sauf_si", "")).strip()
        if len(mot) > MAX_MOT or len(sauf) > MAX_MOT:
            raise HpError(f"ignorer : un mot ne dépasse pas {MAX_MOT} caractères")
        cours = str(r.get("cours", "")).strip()
        regle = {"mot": mot, "cours": group_of.get(cours, cours), "sauf_si": sauf}
        if regle in regles:
            raise HpError(f"ignorer : la règle « {mot} » est écrite deux fois")
        regles.append(regle)
    return regles


def default_path():
    return Path(platformdirs.user_config_dir("hpsync")) / "config.toml"


def _liste(valeur, nom):
    if not isinstance(valeur, list) or not all(isinstance(x, str) for x in valeur):
        raise HpError(f"{nom} doit être une liste de textes")
    return valeur


def normaliser(data):
    """Un seul horaire HyperPlanning. Un bloc [[feeds]] unique (ancien format) est lu comme [feed]."""
    data = dict(data)
    horaires = data.pop("feeds", None)
    if isinstance(horaires, list):
        if len(horaires) > 1:
            raise HpError("un seul horaire HyperPlanning est pris en charge : gardez un seul bloc [[feeds]]")
        if horaires and "feed" not in data:
            data["feed"] = horaires[0]
    return data


def normaliser_lien(url):
    """Un lien webcal:// (ou webcals://), tel qu'HyperPlanning le propose parfois, est un lien https://."""
    url = str(url).strip()
    for ancien in ("webcals://", "webcal://"):
        if url[: len(ancien)].lower() == ancien:
            return "https://" + url[len(ancien):]
    return url


def _url(data):
    bloc = data.get("feed")
    url = bloc.get("url", "") if isinstance(bloc, dict) else ""
    url = normaliser_lien(url) if isinstance(url, str) else url
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        raise HpError("le lien HyperPlanning est manquant ou ne commence pas par https:// ou http://")
    return url


def from_dict(data, digest=""):
    data = normaliser(data)
    out = data.get("output", {})
    dav, flt = data.get("caldav", {}), data.get("filter", {})
    url = _url(data)
    mode = out.get("mode", "export")
    if mode not in ("export", "sync"):
        raise HpError("output.mode doit valoir export ou sync")

    tz = None
    if out.get("timezone"):
        try:
            tz = ZoneInfo(out["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise HpError(f"fuseau inconnu : {out['timezone']}") from None

    rename = dict(data.get("names", {}))
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in rename.items()):
        raise HpError("names : chaque code doit avoir un nom (texte)")
    group_of = {}
    for sujet in data.get("subjects", []):
        codes = _liste(sujet.get("codes"), "subjects.codes")
        if not codes:
            raise HpError("subjects.codes ne peut pas être vide")
        for code in codes:
            if code in group_of:
                raise HpError(f"le code {code} est dans deux groupes")
            group_of[code] = codes[0]
            if sujet.get("name"):
                rename[code] = sujet["name"]

    include = {group_of.get(c, c) for c in _liste(flt.get("include", []), "filter.include")}
    exclude = {group_of.get(c, c) for c in _liste(flt.get("exclude", []), "filter.exclude")}
    if include & exclude:
        raise HpError(f"classé à la fois inclus et exclu : {', '.join(sorted(include & exclude))}")
    as_event = {group_of.get(c, c) for c in _liste(flt.get("evenements", []), "filter.evenements")}
    as_course = {group_of.get(c, c) for c in _liste(flt.get("cours", []), "filter.cours")}
    no_labs = {group_of.get(c, c) for c in _liste(flt.get("sans_labo", []), "filter.sans_labo")}
    if as_event & as_course:
        raise HpError(f"classé à la fois cours et événement : {', '.join(sorted(as_event & as_course))}")
    labo_minutes = flt.get("labo_minutes", 0)
    if isinstance(labo_minutes, bool) or not isinstance(labo_minutes, int) or not 0 <= labo_minutes <= 1440:
        raise HpError("filter.labo_minutes doit être un nombre de minutes entre 0 et 1440 (0 = aucun laboratoire)")

    saisies = data.get("manual", [])
    if not isinstance(saisies, list) or len(saisies) > manual.MAX_ENTREES:
        raise HpError("manual : liste invalide ou trop longue")
    cours_manuels = [manual.valider(m) for m in saisies]
    if len({m["id"] for m in cours_manuels}) != len(cours_manuels):
        raise HpError("manual : la même séance est saisie deux fois")
    notif = notify.valider(data.get("notify", {}))
    ignorer = regles_ignorer(data.get("ignorer", []), group_of)
    bloc = data.get("interface", {})
    theme = bloc.get("theme", "systeme") if isinstance(bloc, dict) else None
    if theme not in apparence.MODES:
        raise HpError("interface.theme doit valoir systeme, clair ou sombre")

    return Config(
        url=url,
        mode=mode,
        out_file=out.get("file", "horaire.ics"),
        cal_name=out.get("name", "Horaire"),
        color=out.get("color", ""),
        tz=tz,
        caldav_url=dav.get("url", ""),
        username=dav.get("username", ""),
        calendar=dav.get("calendar", ""),
        password=dav.get("password", ""),
        digest=digest,
        group_of=group_of,
        rename=rename,
        include=include,
        exclude=exclude,
        as_event=as_event,
        as_course=as_course,
        no_labs=no_labs,
        labo_minutes=labo_minutes,
        manual=cours_manuels,
        ignorer=ignorer,
        theme=theme,
        notif=notif,
    )


def check_permissions(path):
    if os.name != "posix":
        return
    if path.stat().st_mode & 0o077:
        log.warn(f"{path} est lisible par d'autres utilisateurs (chmod 600 {path})")


def load(path=None):
    p = Path(path) if path else default_path()
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        raise HpError(f"config introuvable : {p} (lancez hpsync init)") from None
    except OSError:
        raise HpError(f"config illisible : {p}") from None
    check_permissions(p)
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise HpError("la config doit être en UTF-8") from None
    except tomllib.TOMLDecodeError as e:
        raise HpError(f"config invalide : {e}") from None
    # les réglages d'alerte et d'apparence ne changent pas ce qui est synchronisé : hors de l'empreinte
    # (le classement cours ou événement ne change pas non plus ce qui est écrit dans l'agenda)
    utile = {k: v for k, v in normaliser(data).items() if k not in ("notify", "interface")}
    if isinstance(utile.get("filter"), dict):
        utile["filter"] = {k: v for k, v in utile["filter"].items() if k not in ("evenements", "cours", "sans_labo", "labo_minutes")}
    empreinte = hashlib.sha256(json.dumps(utile, sort_keys=True, default=str).encode()).hexdigest()
    return from_dict(data, empreinte)


def require_sync(cfg):
    if not cfg.calendar:
        raise HpError("caldav.calendar est obligatoire : indiquez l'agenda dédié")
    if not cfg.caldav_url.startswith("https://"):
        raise HpError("caldav.url doit commencer par https://")
    if not cfg.username:
        raise HpError("caldav.username manquant")


def _compte(cfg):
    return f"{cfg.username}@{cfg.caldav_url}"


def nettoyer_mdp(url, mdp):
    """Un mot de passe collé garde souvent un espace ou un retour à la ligne, invisibles dans un champ masqué.
    Ceux d'iCloud n'ont jamais d'espace : on les retire tous."""
    mdp = str(mdp)
    hote = urlparse(str(url)).hostname or ""
    return "".join(mdp.split()) if hote == "icloud.com" or hote.endswith(".icloud.com") else mdp.strip()


def get_password(cfg):
    try:
        mdp = keyring.get_password(SERVICE, _compte(cfg))
    except keyring.errors.KeyringError:
        mdp = None
    mdp = nettoyer_mdp(cfg.caldav_url, mdp or cfg.password or "")  # aussi pour un mot de passe déjà rangé avec un espace
    if not mdp:
        raise HpError("aucun mot de passe CalDAV (trousseau vide, rien dans la config)")
    return mdp


def store_password(cfg, mdp):
    secret.ranger(SERVICE, _compte(cfg), nettoyer_mdp(cfg.caldav_url, mdp))


def _val(v):
    if isinstance(v, list):
        return "[" + ", ".join(_val(x) for x in v) + "]"
    return json.dumps(v, ensure_ascii=False)


def dump(data):
    """Écrit le dict de config en TOML (assez pour ce qu'init produit)."""
    data = normaliser(data)
    out = []
    for section in ("feed", "output", "caldav", "notify", "interface", "names", "filter"):
        valeurs = data.get(section)
        if not valeurs:
            continue
        out.append(f"[{section}]")
        for k, v in valeurs.items():
            if section == "notify" and v == "":
                continue
            cle = json.dumps(k, ensure_ascii=False) if section == "names" else k
            out.append(f"{cle} = {_val(v)}")
        out.append("")
    for bloc in ("subjects", "manual", "ignorer"):
        for entree in data.get(bloc, []):
            out.append(f"[[{bloc}]]")
            for k, v in entree.items():
                if v != "" and v != []:
                    out.append(f"{k} = {_val(v)}")
            out.append("")
    return "\n".join(out)
