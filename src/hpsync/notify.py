import json
import os
import re
import shutil
import smtplib
import ssl
import subprocess
import sys
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

import keyring
import keyring.errors
import platformdirs

from . import log, message, secret, state
from .errors import HpError

SERVICE = "hpsync-smtp"
MAX_HISTORIQUE = 50
ADRESSE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+$")
CONTROLES = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

# Seul Gmail est pris en charge : le serveur est fixé ici, jamais lu dans la config, pour que
# le mot de passe ne puisse partir que vers Google. Le mail part vers une seule adresse, au choix
# entre Gmail et le domaine de l'école : on ne peut pas s'en servir pour écrire à n'importe qui.
SERVEUR_MAIL = "smtp.gmail.com"
PORT_MAIL = 587
DOMAINES_RECEPTION = ("gmail.com", "googlemail.com", "henallux.be")
GMAIL = re.compile(r"^[A-Za-z0-9._+-]+@(gmail|googlemail)\.com$", re.IGNORECASE)

SON_LINUX = Path("/usr/share/sounds/freedesktop/stereo/message.oga")

DEFAUTS = {
    "bulle": True,
    "son": True,
    "mail": False,
    "mdp_enregistre": False,  # simple indication pour la fenêtre, jamais le mot de passe
    "smtp_serveur": "",
    "smtp_port": 587,
    "smtp_securite": "starttls",
    "smtp_utilisateur": "",
    "smtp_mot_de_passe": "",
    "mail_de": "",
    "mail_a": "",
}


def valider(brut):
    n = dict(DEFAUTS)
    n.update({k: v for k, v in brut.items() if k in DEFAUTS})
    n["bulle"], n["son"], n["mail"] = bool(n["bulle"]), bool(n["son"]), bool(n["mail"])
    n["mdp_enregistre"] = bool(n["mdp_enregistre"])
    for cle in ("smtp_serveur", "smtp_securite", "smtp_utilisateur", "smtp_mot_de_passe", "mail_de", "mail_a"):
        n[cle] = str(n[cle]).strip()
    try:
        n["smtp_port"] = int(n["smtp_port"])
    except (TypeError, ValueError):
        raise HpError("port du serveur d'envoi invalide") from None
    if not 1 <= n["smtp_port"] <= 65535:
        raise HpError("port du serveur d'envoi invalide")
    if n["smtp_securite"] not in ("starttls", "ssl"):
        raise HpError("sécurité du serveur d'envoi : starttls ou ssl")
    for cle in ("mail_de", "mail_a"):
        if n[cle] and not ADRESSE.match(n[cle]):
            raise HpError("adresse e-mail invalide")
    if n["mail"]:
        utilisateur = n["smtp_utilisateur"]
        if not GMAIL.match(utilisateur):
            raise HpError("mail : seule une adresse Gmail est prise en charge")
        if n["smtp_serveur"] and n["smtp_serveur"].lower() != SERVEUR_MAIL:
            raise HpError("mail : seul le serveur de Gmail est autorisé")
        if n["mail_a"] and not destinataire_ok(n["mail_a"]):
            raise HpError("mail : l'adresse de réception doit être une adresse Gmail ou de l'école (henallux.be)")
        n.update(smtp_serveur=SERVEUR_MAIL, smtp_port=PORT_MAIL, smtp_securite="starttls", mail_a=n["mail_a"] or utilisateur, mail_de=utilisateur)
    return n


def nettoyer(texte, limite):
    return CONTROLES.sub(" ", str(texte))[:limite]


def destinataire_ok(adresse):
    if not ADRESSE.match(adresse):
        return False
    domaine = adresse.rsplit("@", 1)[1].lower()
    return any(domaine == d or domaine.endswith("." + d) for d in DOMAINES_RECEPTION)


# historique

def _fichier_historique():
    return Path(platformdirs.user_data_dir("hpsync")) / "historique.json"


def lire_historique():
    try:
        donnees = json.loads(_fichier_historique().read_text(encoding="utf-8"))
        return donnees if isinstance(donnees, list) else []
    except (OSError, ValueError):
        return []


def ajouter_historique(resume, lignes):
    entree = {"date": datetime.now().astimezone().isoformat(timespec="minutes"), "resume": resume, "lignes": lignes[:100]}
    liste = [entree] + lire_historique()
    state.write_atomic(_fichier_historique(), json.dumps(liste[:MAX_HISTORIQUE], ensure_ascii=False, indent=1).encode())


# bulle du bureau : le texte passe en argument ou en variable d'environnement, jamais dans un script

def _son_linux():
    """Petit bruit discret, au mieux : aucun échec ici ne doit gêner l'alerte."""
    if SON_LINUX.exists():
        for lecteur, volume in (("paplay", "--volume=30000"), ("pw-play", "--volume=0.45")):
            if shutil.which(lecteur):
                args = [lecteur, volume, str(SON_LINUX)]
                break
        else:
            args = None
    else:
        args = None
    if args is None and shutil.which("canberra-gtk-play"):
        args = ["canberra-gtk-play", "-i", "message-new-instant"]
    if args:
        try:
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def bulle(titre, texte, son=True):
    titre, texte = nettoyer(titre, 80), nettoyer(texte, 400)
    env = None
    if sys.platform.startswith("linux"):
        if not shutil.which("notify-send"):
            raise HpError("notify-send introuvable (paquet libnotify-bin)")
        args = ["notify-send", "--app-name=hpsync", "--", titre, texte]
    elif sys.platform == "darwin":
        args = [
            "osascript",
            "-e", "on run argv",
            "-e", "display notification (item 1 of argv) with title (item 2 of argv)" + (' sound name "Pop"' if son else ""),
            "-e", "end run",
            texte,
            titre,
        ]
    elif os.name == "nt":
        script = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "Add-Type -AssemblyName System.Drawing;"
            "$n = New-Object System.Windows.Forms.NotifyIcon;"
            "$n.Icon = [System.Drawing.SystemIcons]::Information;"
            "$n.Visible = $true;"
            "$n.ShowBalloonTip(10000, $env:HPSYNC_TITRE, $env:HPSYNC_TEXTE, 'Info');"
            + ("[System.Media.SystemSounds]::Asterisk.Play();" if son else "")
            + "Start-Sleep -Seconds 11; $n.Dispose()"
        )
        env = {**os.environ, "HPSYNC_TITRE": titre, "HPSYNC_TEXTE": texte}
        try:
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            raise HpError("notification impossible (PowerShell introuvable)") from None
        return
    else:
        raise HpError("notifications du bureau non prises en charge sur ce système")
    try:
        r = subprocess.run(args, capture_output=True, timeout=15, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise HpError("notification du bureau impossible") from None
    if r.returncode != 0:
        raise HpError("notification du bureau refusée par le système")
    if son and sys.platform.startswith("linux"):
        _son_linux()


# mail

def _compte(notif):
    return f"{notif['smtp_utilisateur']}@{SERVEUR_MAIL}"


def mot_de_passe(notif):
    try:
        mdp = keyring.get_password(SERVICE, _compte(notif))
    except keyring.errors.KeyringError:
        mdp = None
    mdp = mdp or notif["smtp_mot_de_passe"]
    if not mdp:
        raise HpError("aucun mot de passe pour le serveur d'envoi")
    return mdp


def stocker_mot_de_passe(notif, mdp):
    secret.ranger(SERVICE, _compte(notif), mdp)


def courriel(notif, sujet, lignes, mdp=""):
    """Envoie via Gmail seulement, chiffré, vers une adresse Gmail ou de l'école. Le serveur n'est jamais lu de la config."""
    adresse = notif["smtp_utilisateur"]
    cible = notif.get("mail_a") or adresse
    if not GMAIL.match(adresse):
        raise HpError("mail : seule une adresse Gmail est prise en charge")
    if not destinataire_ok(cible):
        raise HpError("mail : l'adresse de réception doit être une adresse Gmail ou de l'école (henallux.be)")
    msg = EmailMessage()
    msg["Subject"] = nettoyer(sujet, 120).replace("\n", " ")
    msg["From"] = adresse
    msg["To"] = cible
    msg.set_content("\n".join(nettoyer(ligne, 300) for ligne in lignes) + "\n")
    contexte = ssl.create_default_context()
    mdp = mdp or mot_de_passe(notif)
    try:
        with smtplib.SMTP(SERVEUR_MAIL, PORT_MAIL, timeout=20) as s:
            s.starttls(context=contexte)
            s.login(adresse, mdp)
            s.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise HpError(f"mail non envoyé : {type(e).__name__}") from None


# point d'entrée après une synchro

def composer(changes):
    """Les textes d'une alerte : (titre de bulle, texte de bulle, sujet du mail, lignes du mail)."""
    n = len(changes)
    resume = f"{n} changement{'s' if n > 1 else ''}"
    courtes = [message.court(c) for c in changes[:3]]
    if n > 3:
        courtes.append(f"et {n - 3} autre{'s' if n - 3 > 1 else ''}")
    lignes = []
    for c in changes:
        lignes += [c, ""]
    return f"hpsync : {resume}", "\n".join(courtes), f"Horaire : {resume}", lignes


def avertir(notif, changes, premiere=False, interactif=False):
    """Historique toujours, bulle et mail seulement pour un passage automatique."""
    if not changes:
        return
    n = len(changes)
    titre, texte, sujet, lignes = composer(changes)
    try:
        if premiere:
            ajouter_historique(f"Premier passage : {n} événement{'s' if n > 1 else ''} créé{'s' if n > 1 else ''}", [])
        else:
            ajouter_historique(f"{n} changement{'s' if n > 1 else ''}", changes)
    except OSError:
        log.warn("historique non enregistré")
    if premiere or interactif:
        return
    if notif["bulle"]:
        try:
            bulle(titre, texte, notif["son"])
        except HpError as e:
            log.warn(str(e))
    if notif["mail"]:
        try:
            courriel(notif, sujet, lignes)
        except HpError as e:
            log.warn(str(e))
