import subprocess
import tomllib
from argparse import Namespace
from email import message_from_bytes

import keyring.errors
import pytest

from hpsync import caldav_sync, cli, config, feed, gui, notify, state
from hpsync.errors import HpError

from conftest import FIXTURES, FauxAgenda

# les vraies fonctions, avant que la fixture automatique ne les remplace
BULLE = notify.bulle
COURRIEL = notify.courriel

ADRESSE = "etu.exemple@gmail.com"
MAIL = {"mail": True, "smtp_utilisateur": ADRESSE, "smtp_mot_de_passe": "mdp"}


def test_valider_valeurs_par_defaut():
    n = notify.valider({})
    assert n["bulle"] is True and n["mail"] is False and n["smtp_port"] == 587 and n["smtp_securite"] == "starttls"


@pytest.mark.parametrize(
    "changement",
    [
        {"smtp_utilisateur": "etu@example.test"},  # pas Gmail
        {"smtp_utilisateur": "etu@gmail.com.example.test"},
        {"smtp_utilisateur": "etu@gmail.com, autre@gmail.com"},
        {"smtp_utilisateur": ""},
        {"smtp_serveur": "smtp.example.test"},  # serveur imposé
        {"mail_a": "pas une adresse"},
        {"mail_a": "sans-arobase.example.test"},
        {"mail_a": "a@gmail.com, b@gmail.com"},  # une seule adresse
    ],
)
def test_valider_refuse(changement):
    with pytest.raises(HpError):
        notify.valider({**MAIL, **changement})


def test_valider_impose_gmail_starttls_et_soi_meme():
    n = notify.valider({**MAIL, "smtp_port": 25, "smtp_securite": "ssl"})
    assert (n["smtp_serveur"], n["smtp_port"], n["smtp_securite"]) == ("smtp.gmail.com", 587, "starttls")
    assert n["mail_a"] == n["mail_de"] == ADRESSE  # sans destinataire choisi : soi-même
    assert notify.valider({**MAIL, "smtp_utilisateur": "Etu@GoogleMail.com", "smtp_serveur": "SMTP.GMAIL.COM"})["mail"]


@pytest.mark.parametrize("cible", ["etu@student.ecole.example.test", "etu@univ.fr", "autre@gmail.com", "Etu@UNIVERSITE.EDU"])
def test_reception_sur_n_importe_quelle_adresse(cible):
    n = notify.valider({**MAIL, "mail_a": cible})
    assert n["mail_a"] == cible and n["mail_de"] == ADRESSE


def test_sans_mail_rien_n_est_exige():
    assert notify.valider({"mail": False, "smtp_serveur": "autre.example.test"})["mail"] is False


def test_nettoyer_retire_les_caracteres_de_controle_et_coupe():
    assert notify.nettoyer("a\x00b\x1bc", 10) == "a b c"
    assert len(notify.nettoyer("x" * 1000, 50)) == 50


def test_bulle_linux_sans_shell_ni_injection(monkeypatch):
    appels = []
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setattr(notify.shutil, "which", lambda nom: "/usr/bin/notify-send")
    monkeypatch.setattr(notify.subprocess, "run", lambda args, **kw: appels.append((args, kw)) or subprocess.CompletedProcess(args, 0))
    BULLE("--hint=x", "Modifié : $(reboot) ; `id`\x07")
    args, kw = appels[0]
    assert isinstance(args, list) and "shell" not in kw
    assert args[:2] == ["notify-send", "--app-name=hpsync"] and args[2] == "--"  # un titre qui ressemble à une option reste un titre
    assert "\x07" not in args[4]


@pytest.fixture
def lecteurs(monkeypatch, tmp_path):
    """Linux avec notify-send et paplay ; renvoie les lecteurs de son lancés."""
    lances = []
    fichier = tmp_path / "message.oga"
    fichier.write_bytes(b"x")
    monkeypatch.setattr(notify, "SON_LINUX", fichier)
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setattr(notify.shutil, "which", lambda nom: f"/usr/bin/{nom}" if nom in ("notify-send", "paplay") else None)
    monkeypatch.setattr(notify.subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(args, 0))
    monkeypatch.setattr(notify.subprocess, "Popen", lambda args, **kw: lances.append(args))
    return lances


def test_bulle_joue_un_petit_son_doux(lecteurs):
    BULLE("t", "x")
    assert len(lecteurs) == 1 and lecteurs[0][0] == "paplay" and lecteurs[0][1].startswith("--volume=")


def test_bulle_sans_son_si_desactive(lecteurs):
    BULLE("t", "x", son=False)
    assert lecteurs == []


def test_bulle_sans_lecteur_de_son_reste_silencieuse_sans_erreur(lecteurs, monkeypatch):
    monkeypatch.setattr(notify.shutil, "which", lambda nom: "/usr/bin/notify-send" if nom == "notify-send" else None)
    BULLE("t", "x")  # ne lève rien
    assert lecteurs == []


def test_bulle_son_repli_canberra(lecteurs, monkeypatch):
    monkeypatch.setattr(notify, "SON_LINUX", notify.Path("/inexistant.oga"))
    monkeypatch.setattr(notify.shutil, "which", lambda nom: f"/usr/bin/{nom}" if nom in ("notify-send", "canberra-gtk-play") else None)
    BULLE("t", "x")
    assert lecteurs[0][0] == "canberra-gtk-play"


def test_bulle_echec_du_lecteur_ignore(lecteurs, monkeypatch):
    def boum(*a, **kw):
        raise OSError("pas de son")

    monkeypatch.setattr(notify.subprocess, "Popen", boum)
    BULLE("t", "x")  # ne lève rien


def test_bulle_sans_notify_send_ou_refusee(monkeypatch):
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setattr(notify.shutil, "which", lambda nom: None)
    with pytest.raises(HpError, match="notify-send"):
        BULLE("t", "x")
    monkeypatch.setattr(notify.shutil, "which", lambda nom: "/usr/bin/notify-send")
    monkeypatch.setattr(notify.subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(args, 1))
    with pytest.raises(HpError, match="refusée"):
        BULLE("t", "x")


class FauxSMTP:
    instances = []

    def __init__(self, hote, port, **kw):
        self.hote, self.port, self.kw, self.actions, self.msg = hote, port, kw, [], None
        FauxSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        self.actions.append(("starttls", context is not None))

    def login(self, user, mdp):
        self.actions.append(("login", user, mdp))

    def send_message(self, msg):
        self.msg = msg


@pytest.fixture
def smtp(monkeypatch):
    FauxSMTP.instances = []
    monkeypatch.setattr(notify.smtplib, "SMTP", FauxSMTP)
    monkeypatch.setattr(notify.smtplib, "SMTP_SSL", FauxSMTP)
    monkeypatch.setattr(notify.keyring, "get_password", lambda *a: None)
    return FauxSMTP


def test_mail_vers_gmail_chiffre_avant_le_mot_de_passe(smtp):
    COURRIEL(notify.valider(MAIL), "hpsync : 1 changement", ["Supprimé : Droit"])
    envoi = smtp.instances[0]
    assert (envoi.hote, envoi.port) == ("smtp.gmail.com", 587)
    assert envoi.actions == [("starttls", True), ("login", ADRESSE, "mdp")]
    assert envoi.msg["To"] == ADRESSE and envoi.msg["From"] == ADRESSE
    assert "Supprimé : Droit" in envoi.msg.get_content()


def test_mail_vers_l_adresse_de_l_ecole(smtp):
    COURRIEL(notify.valider({**MAIL, "mail_a": "etu@student.ecole.example.test"}), "s", ["x"])
    envoi = smtp.instances[0]
    assert envoi.msg["To"] == "etu@student.ecole.example.test" and envoi.msg["From"] == ADRESSE
    assert envoi.actions[-1] == ("login", ADRESSE, "mdp")


def test_mail_ignore_un_serveur_force_et_refuse_plusieurs_destinataires(smtp):
    # même un dict qui n'est pas passé par valider ne peut pas viser un autre serveur ou destinataire
    base = notify.valider(MAIL)
    COURRIEL({**base, "smtp_serveur": "pirate.example.test", "smtp_port": 25}, "s", ["x"])
    envoi = smtp.instances[0]
    assert (envoi.hote, envoi.port) == ("smtp.gmail.com", 587)
    with pytest.raises(HpError):
        COURRIEL({**base, "mail_a": "victime@example.test, autre@example.test"}, "s", ["x"])
    assert len(smtp.instances) == 1


def test_mail_refuse_une_adresse_non_gmail(smtp):
    with pytest.raises(HpError):
        COURRIEL({**notify.valider(MAIL), "smtp_utilisateur": "etu@example.test"}, "s", ["x"])
    assert smtp.instances == []


def test_mail_sujet_sans_saut_de_ligne(smtp):
    COURRIEL(notify.valider(MAIL), "ok\r\nBcc: autre@example.test", ["x"])
    entetes = message_from_bytes(smtp.instances[0].msg.as_bytes())
    assert entetes["Bcc"] is None


def test_mail_erreur_sans_fuite_du_mot_de_passe(monkeypatch):
    monkeypatch.setattr(notify.keyring, "get_password", lambda *a: None)

    def casse(*a, **kw):
        raise OSError("connexion refusée pour mdp")

    monkeypatch.setattr(notify.smtplib, "SMTP", casse)
    with pytest.raises(HpError) as e:
        COURRIEL(notify.valider(MAIL), "s", ["x"])
    assert "mdp" not in str(e.value) and "OSError" in str(e.value)


def test_mot_de_passe_trousseau_puis_config(monkeypatch):
    monkeypatch.setattr(notify.keyring, "get_password", lambda service, compte: "du-trousseau")
    assert notify.mot_de_passe(notify.valider(MAIL)) == "du-trousseau"
    monkeypatch.setattr(notify.keyring, "get_password", lambda *a: (_ for _ in ()).throw(keyring.errors.KeyringError()))
    assert notify.mot_de_passe(notify.valider(MAIL)) == "mdp"
    with pytest.raises(HpError):
        notify.mot_de_passe(notify.valider({**MAIL, "smtp_mot_de_passe": ""}))


def test_historique_garde_les_50_derniers():
    for i in range(60):
        notify.ajouter_historique(f"{i} changement", [f"ligne {i}"])
    liste = notify.lire_historique()
    assert len(liste) == notify.MAX_HISTORIQUE and liste[0]["resume"] == "59 changement"


def test_historique_illisible_ignore(tmp_path):
    (tmp_path / "historique.json").write_text("pas du json")
    assert notify.lire_historique() == []


def test_avertir_bulle_et_mail(alertes_isolees):
    notif = notify.valider({**MAIL, "bulle": True})
    blocs = [f"Modifié : cours {i}, lundi 14/12\n  Salle : A -> B" for i in range(5)]
    notify.avertir(notif, blocs)
    titre, texte = alertes_isolees["bulles"][0]
    assert titre == "hpsync : 5 changements"
    assert texte.split("\n") == [f"Modifié : cours {i}, lundi 14/12 (Salle : A -> B)" for i in range(3)] + ["et 2 autres"]
    sujet, lignes = alertes_isolees["mails"][0]
    assert sujet == "Horaire : 5 changements"
    assert all(b in lignes for b in blocs) and lignes[-1] == "" and lignes[0] == blocs[0]
    assert notify.lire_historique()[0]["resume"] == "5 changements"
    assert notify.lire_historique()[0]["lignes"] == blocs


def test_avertir_silencieux_au_premier_passage_et_depuis_la_fenetre(alertes_isolees):
    notif = notify.valider({**MAIL})
    notify.avertir(notif, ["Nouveau : x"] * 40, premiere=True)
    notify.avertir(notif, ["Nouveau : y"], interactif=True)
    assert alertes_isolees == {"bulles": [], "mails": []}
    assert "Premier passage" in notify.lire_historique()[1]["resume"] and len(notify.lire_historique()) == 2


def test_avertir_rien_a_signaler(alertes_isolees):
    notify.avertir(notify.valider({}), [])
    assert alertes_isolees["bulles"] == [] and notify.lire_historique() == []


def test_avertir_une_erreur_d_envoi_ne_fait_pas_echouer(monkeypatch):
    def boum(*a, **kw):
        raise HpError("échec")

    monkeypatch.setattr(notify, "bulle", boum)
    monkeypatch.setattr(notify, "courriel", boum)
    notify.avertir(notify.valider(MAIL), ["Supprimé : x"])  # ne lève rien


def test_config_roundtrip_et_empreinte_independante_des_alertes(tmp_path):
    base = {
        "feeds": [{"url": "https://h.example.test/x"}],
        "output": {"mode": "export", "file": str(tmp_path / "h.ics")},
        "filter": {"exclude": []},
    }
    chemins = []
    for notif in ({}, {"bulle": False, "mail": True, "smtp_utilisateur": "e.x@gmail.com"}):
        chemin = tmp_path / f"c{len(chemins)}.toml"
        chemin.write_text(config.dump({**base, "notify": notif}), encoding="utf-8")
        chemin.chmod(0o600)
        chemins.append(chemin)
    a, b = (config.load(c) for c in chemins)
    assert a.digest == b.digest and b.notif["mail"] is True and a.notif["bulle"] is True
    assert "smtp_mot_de_passe" not in tomllib.loads(chemins[1].read_text())["notify"]


# synchro de bout en bout

@pytest.fixture
def monde(tmp_path, monkeypatch):
    agenda = FauxAgenda()
    agenda.ajouter_perso("perso-1")
    flux = {"corps": (FIXTURES / "feed_anonymise.ics").read_bytes()}
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: (flux["corps"], {}))
    monkeypatch.setattr(caldav_sync, "open_calendar", lambda cfg, mdp: agenda)
    monkeypatch.setattr(state, "state_path", lambda cfg: tmp_path / "state.json")
    chemin = tmp_path / "config.toml"
    data = {
        "feeds": [{"url": "https://hp.example.test/a?icalsecurise=X"}],
        "output": {"mode": "sync", "timezone": "UTC"},
        "caldav": {"url": "https://dav.example.test", "username": "etu", "calendar": "Horaire", "password": "mdp"},
        "subjects": [{"codes": ["XX-RS102-R102A", "XX-SY102-R102X"]}],
        "filter": {"include": ["XX-PR101-P101", "XX-RS102-R102A", "XX-SM301-S301", "XX-PJ401-J401"], "exclude": ["XX-LG201-AL1", "XX-LG202-NL1"]},
    }
    chemin.write_text(config.dump(data), encoding="utf-8")
    chemin.chmod(0o600)
    return Namespace(chemin=chemin, flux=flux, agenda=agenda, data=data)


def passage(monde, **extra):
    args = Namespace(config=str(monde.chemin), dry_run=False, force=False, verbose=False, **extra)
    cli.cmd_sync(args)


def test_premiere_synchro_silencieuse_puis_alerte_sur_changement(monde, alertes_isolees):
    passage(monde)
    assert alertes_isolees["bulles"] == []
    assert "Premier passage" in notify.lire_historique()[0]["resume"]

    monde.flux["corps"] = (FIXTURES / "feed_apres.ics").read_bytes()
    passage(monde)
    assert len(alertes_isolees["bulles"]) == 1
    historique = notify.lire_historique()[0]
    assert historique["lignes"] and all(x.split(" : ")[0] in ("Ajouté", "Modifié", "Supprimé") for x in historique["lignes"])
    assert not any("Dentiste" in x for x in historique["lignes"])  # l'agenda perso n'est jamais cité


def test_pas_d_alerte_si_rien_ne_change(monde, alertes_isolees):
    passage(monde)
    passage(monde)
    assert alertes_isolees["bulles"] == []


def test_pas_d_alerte_depuis_la_fenetre_ni_apres_un_changement_de_config(monde, alertes_isolees):
    passage(monde)
    monde.flux["corps"] = (FIXTURES / "feed_apres.ics").read_bytes()
    passage(monde, notifier=False)
    assert alertes_isolees["bulles"] == []

    monde.data["filter"]["exclude"].append("XX-PR101-P101")
    monde.data["filter"]["include"].remove("XX-PR101-P101")
    monde.chemin.write_text(config.dump(monde.data), encoding="utf-8")
    monde.chemin.chmod(0o600)
    passage(monde)
    assert alertes_isolees["bulles"] == []


def test_simulation_n_ecrit_pas_d_historique(monde, alertes_isolees):
    passage(monde)
    avant = notify.lire_historique()
    monde.flux["corps"] = (FIXTURES / "feed_apres.ics").read_bytes()
    cli.cmd_sync(Namespace(config=str(monde.chemin), dry_run=True, force=False, verbose=False))
    assert notify.lire_historique() == avant and alertes_isolees["bulles"] == []


# logique de la fenêtre

@pytest.fixture
def appli(tmp_path, monkeypatch):
    brut = (FIXTURES / "feed_anonymise.ics").read_bytes()
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: (brut, {}))
    app = gui.Appli(tmp_path / "config.toml")
    gui.charger_flux(app, "https://hp.example.test/a?icalsecurise=X")
    gui.choisir_cours(app, [])
    gui.enregistrer_agenda(app, {"cible": "fichier", "fichier": str(tmp_path / "h.ics")})
    return app


def corps(**extra):
    return {"bulle": True, "mail": True, "smtp_utilisateur": ADRESSE, "smtp_mot_de_passe": "secret", **extra}


def test_enregistrer_alertes_met_le_mot_de_passe_au_trousseau(appli, monkeypatch):
    rangé = {}
    monkeypatch.setattr(notify.keyring, "set_password", lambda s, c, m: rangé.update({(s, c): m}))
    gui.enregistrer_alertes(appli, corps())
    assert rangé == {("hpsync-smtp", f"{ADRESSE}@smtp.gmail.com"): "secret"}
    texte = appli.chemin.read_text()
    assert "secret" not in texte and "smtp.gmail.com" in texte
    assert config.load(appli.chemin).notif["mail_a"] == ADRESSE
    gui.enregistrer_alertes(appli, corps(mail_a="etu@student.ecole.example.test"))
    assert config.load(appli.chemin).notif["mail_a"] == "etu@student.ecole.example.test"
    with pytest.raises(HpError):
        gui.enregistrer_alertes(appli, corps(mail_a="pas une adresse"))


def test_enregistrer_alertes_sans_mot_de_passe_connu_refuse(appli, monkeypatch):
    monkeypatch.setattr(notify.keyring, "get_password", lambda *a: None)
    with pytest.raises(HpError, match="mot de passe"):
        gui.enregistrer_alertes(appli, corps(smtp_mot_de_passe=""))
    assert "notify" not in appli.data


def test_enregistrer_alertes_trousseau_indisponible(appli, monkeypatch):
    def hs(*a):
        raise keyring.errors.KeyringError("absent")

    monkeypatch.setattr(notify.keyring, "set_password", hs)
    with pytest.raises(gui.TrousseauIndisponible):
        gui.enregistrer_alertes(appli, corps())
    gui.enregistrer_alertes(appli, corps(dans_config=True))
    assert config.load(appli.chemin).notif["smtp_mot_de_passe"] == "secret"


def test_enregistrer_alertes_bulle_seule_et_adresse_invalide(appli):
    gui.enregistrer_alertes(appli, {"bulle": False, "mail": False})
    assert config.load(appli.chemin).notif["bulle"] is False
    with pytest.raises(HpError):
        gui.enregistrer_alertes(appli, corps(smtp_utilisateur="etu@example.test"))
    assert config.load(appli.chemin).notif["mail"] is False


def test_tester_bulle_et_historique_texte(alertes_isolees):
    assert "bulle" in gui.tester_bulle({"son": False})
    assert alertes_isolees["bulles"] == [("hpsync", "Test de notification")]
    assert gui.historique_texte() == ""
    notify.ajouter_historique("1 changement", ["Supprimé : Droit"])
    assert "1 changement" in gui.historique_texte() and "Supprimé : Droit" in gui.historique_texte()


def test_les_essais_envoient_un_message_simple(alertes_isolees):
    gui.tester_bulle({"son": False})
    assert alertes_isolees["bulles"] == [("hpsync", "Test de notification")]
    gui.tester_mail(corps())
    sujet, lignes = alertes_isolees["mails"][0]
    assert sujet == "hpsync : essai" and lignes == ["Ceci est un mail de test de hpsync. Tout fonctionne."]


def test_tester_mail_utilise_la_saisie_sans_rien_enregistrer(tmp_path, monkeypatch):
    vus = []
    monkeypatch.setattr(notify, "courriel", lambda notif, sujet, lignes, mdp="": vus.append((notif, mdp)))
    texte = gui.tester_mail(corps(mail=False))  # coché ou non, un test de mail envoie un mail
    assert vus[0][1] == "secret" and vus[0][0]["mail_a"] == ADRESSE
    assert ADRESSE in texte
    assert not (tmp_path / "config.toml").exists()


def test_tester_mail_refuse_une_saisie_incomplete():
    with pytest.raises(HpError):
        gui.tester_mail(corps(smtp_utilisateur=""))
    with pytest.raises(HpError):
        gui.tester_mail(corps(smtp_utilisateur="etu@example.test"))


def test_courriel_avec_mot_de_passe_saisi(smtp):
    COURRIEL(notify.valider({**MAIL, "smtp_mot_de_passe": ""}), "s", ["x"], mdp="saisi")
    assert ("login", ADRESSE, "saisi") in smtp.instances[0].actions


def test_mot_de_passe_gardé_d_une_session_a_l_autre(appli, monkeypatch, tmp_path):
    coffre = {}
    monkeypatch.setattr(notify.keyring, "set_password", lambda s, c, m: coffre.update({(s, c): m}))
    monkeypatch.setattr(notify.keyring, "get_password", lambda s, c: coffre.get((s, c)))
    gui.enregistrer_alertes(appli, corps())
    assert appli.data["notify"]["mdp_enregistre"] is True

    # nouvelle ouverture de l'application : le champ est vide, mais rien n'est à recopier
    rouverte = gui.Appli(appli.chemin)
    assert rouverte.data["notify"]["mdp_enregistre"] is True
    gui.enregistrer_alertes(rouverte, corps(smtp_mot_de_passe="", bulle=False))
    assert config.load(appli.chemin).notif["bulle"] is False and list(coffre.values()) == ["secret"]
    vus = []
    monkeypatch.setattr(notify, "courriel", lambda notif, sujet, lignes, mdp="": vus.append(mdp))
    gui.tester_mail(corps(smtp_mot_de_passe=""))
    assert vus == [""]  # vide : c'est courriel() qui va lire le trousseau
    assert notify.mot_de_passe(notify.valider(MAIL | {"smtp_mot_de_passe": ""})) == "secret"


def test_changer_d_adresse_redemande_le_mot_de_passe(appli, monkeypatch):
    coffre = {}
    monkeypatch.setattr(notify.keyring, "set_password", lambda s, c, m: coffre.update({(s, c): m}))
    monkeypatch.setattr(notify.keyring, "get_password", lambda s, c: coffre.get((s, c)))
    gui.enregistrer_alertes(appli, corps())
    with pytest.raises(HpError, match="mot de passe"):
        gui.enregistrer_alertes(appli, corps(smtp_utilisateur="autre.compte@gmail.com", smtp_mot_de_passe=""))
