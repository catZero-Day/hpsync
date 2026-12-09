import os
from argparse import Namespace
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import keyring.errors
import pytest

from hpsync import activite, config, feed, gui
from hpsync.errors import HpError

from conftest import FIXTURES

LIEN = "https://hp.example.test/ical?icalsecurise=FAUXJETON"


@pytest.fixture
def app(tmp_path, monkeypatch):
    brut = (FIXTURES / "feed_anonymise.ics").read_bytes()
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: (brut, {}))
    return gui.Appli(tmp_path / "config.toml")


def installer(app, tmp_path, exclure=("XX-LG201-AL1", "XX-LG202-NL1")):
    """Installation complète en mode fichier, comme l'assistant."""
    gui.charger_flux(app, LIEN)
    gui.choisir_cours(app, exclure)
    gui.enregistrer_agenda(app, {"cible": "fichier", "fichier": str(tmp_path / "horaire.ics")})


def test_charger_liste_les_cours_sans_renvoyer_le_lien(app):
    lignes = gui.charger_flux(app, LIEN)
    assert "FAUXJETON" not in str(lignes)
    assert {"Programmation", "Allemand", "Néerlandais"} <= {c["nom"] for c in lignes}
    # cours et examen du même nom : une seule ligne
    assert sum(c["nom"] == "Réseaux" for c in lignes) == 1
    assert not app.configuree


def test_lien_vide_ou_d_un_autre_type_refuse(app):
    with pytest.raises(HpError, match="https"):
        gui.charger_flux(app, "ftp://hp.example.test/x")
    with pytest.raises(HpError, match="https"):
        gui.charger_flux(app, "")


def test_installation_puis_lancer(app, tmp_path):
    installer(app, tmp_path)
    assert app.configuree
    texte = app.chemin.read_text(encoding="utf-8")
    assert 'exclude = ["XX-LG201-AL1", "XX-LG202-NL1"]' in texte and 'cible = "fichier"' in texte
    if os.name == "posix":
        assert app.chemin.stat().st_mode & 0o077 == 0
    simule = gui.lancer(app, True)
    assert "FAUXJETON" not in simule and not (tmp_path / "horaire.ics").exists()
    assert "événements écrits" in gui.lancer(app, False)
    assert "Allemand" not in (tmp_path / "horaire.ics").read_text()


def test_choisir_cours_refuse_zero_ou_inconnu(app):
    lignes = gui.charger_flux(app, LIEN)
    with pytest.raises(HpError, match="au moins un"):
        gui.choisir_cours(app, [c["key"] for c in lignes])
    with pytest.raises(HpError, match="inconnue"):
        gui.choisir_cours(app, ["../x"])


def test_agenda_avant_les_cours_refuse(app):
    gui.charger_flux(app, LIEN)
    with pytest.raises(HpError, match="cours"):
        gui.enregistrer_agenda(app, {"cible": "fichier"})


def test_reouverture_restaure_les_choix_et_signale_les_nouveaux(app, tmp_path, monkeypatch):
    installer(app, tmp_path)
    reouvert = gui.Appli(app.chemin)
    assert reouvert.configuree
    lignes = {c["key"]: c for c in gui.charger_flux(reouvert)}
    assert lignes["XX-LG201-AL1"]["coche"] is False and lignes["XX-PR101-P101"]["coche"] is True
    assert not any(c["nouveau"] for c in lignes.values())
    # un cours apparu depuis : coché et marqué nouveau
    reouvert.data["filter"]["include"].remove("XX-SM301-S301")
    lignes = {c["key"]: c for c in gui.charger_flux(reouvert)}
    assert lignes["XX-SM301-S301"]["nouveau"] and lignes["XX-SM301-S301"]["coche"]


def test_modifier_les_cours_apres_installation(app, tmp_path):
    installer(app, tmp_path)
    gui.charger_flux(app)
    gui.choisir_cours(app, ["XX-LG201-AL1", "XX-LG202-NL1", "XX-SM301-S301"])
    assert "XX-SM301-S301" in app.chemin.read_text()
    assert "XX-SM301-S301" in config.load(app.chemin).exclude


def test_changer_de_lien_garde_le_reste(app, tmp_path):
    installer(app, tmp_path)
    gui.enregistrer_lien(app, "https://autre.example.test/ical?icalsecurise=AUTRE")
    texte = app.chemin.read_text()
    assert "AUTRE" in texte and "FAUXJETON" not in texte and 'exclude = ["XX-LG201-AL1"' in texte


def test_sync_sans_agenda_refuse(app):
    gui.charger_flux(app, LIEN)
    gui.choisir_cours(app, [])  # aucun cours exclu
    dav = {"url": "https://d.example.test", "username": "u", "calendar": "", "password": "x"}
    with pytest.raises(HpError, match="agenda"):
        gui.enregistrer_agenda(app, {"cible": "caldav", "caldav": dav})
    assert not app.chemin.exists()


def test_apple_utilise_icloud_et_le_trousseau(app, monkeypatch):
    rangé = {}
    monkeypatch.setattr(config, "store_password", lambda cfg, mdp: rangé.update(url=cfg.caldav_url, mdp=mdp))
    gui.charger_flux(app, LIEN)
    gui.choisir_cours(app, [])
    gui.enregistrer_agenda(app, {"cible": "apple", "caldav": {"username": "etu@example.test", "calendar": "Horaire", "password": "mdp-test"}})
    assert rangé == {"url": gui.ICLOUD, "mdp": "mdp-test"}
    assert "mdp-test" not in app.chemin.read_text()
    assert config.load(app.chemin).mode == "sync"


def test_mot_de_passe_vide_garde_l_ancien_pour_le_meme_compte(app, monkeypatch):
    monkeypatch.setattr(config, "store_password", lambda cfg, mdp: None)
    gui.charger_flux(app, LIEN)
    gui.choisir_cours(app, [])
    dav = {"username": "etu@example.test", "calendar": "Horaire", "password": "mdp-test"}
    gui.enregistrer_agenda(app, {"cible": "apple", "caldav": dav})
    gui.enregistrer_agenda(app, {"cible": "apple", "caldav": {**dav, "calendar": "Autre", "password": ""}})
    assert 'calendar = "Autre"' in app.chemin.read_text()
    with pytest.raises(HpError, match="Mot de passe"):
        gui.enregistrer_agenda(app, {"cible": "apple", "caldav": {**dav, "username": "autre@example.test", "password": ""}})


def test_trousseau_indisponible_demande_l_accord(app, monkeypatch):
    def refuse(cfg, mdp):
        raise keyring.errors.NoKeyringError()

    monkeypatch.setattr(config, "store_password", refuse)
    gui.charger_flux(app, LIEN)
    gui.choisir_cours(app, [])
    corps = {"cible": "apple", "caldav": {"username": "etu@example.test", "calendar": "Horaire", "password": "mdp-test"}}
    with pytest.raises(gui.TrousseauIndisponible):
        gui.enregistrer_agenda(app, corps)
    assert not app.chemin.exists()
    corps["caldav"]["dans_config"] = True
    gui.enregistrer_agenda(app, corps)
    assert 'password = "mdp-test"' in app.chemin.read_text()


def test_lancer_masque_les_erreurs_dans_la_sortie(app):
    app.chemin.write_text("pas du toml [")
    assert "erreur" in gui.lancer(app, False)


def test_images_d_aide_presentes():
    for nom in ("etape1.png", "etape2.png"):
        assert (gui.IMAGES / nom).read_bytes().startswith(b"\x89PNG")


def test_sans_tkinter_message_clair(monkeypatch):
    monkeypatch.setattr(gui, "tk", None)
    with pytest.raises(HpError, match="python3-tk"):
        gui.run(Namespace(config=None))


# la fenêtre avec un faux tkinter : vérifie le code et les enchaînements, pas l'affichage

class FauxVar:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


@pytest.fixture
def ouvrir(monkeypatch):
    faux_tk = MagicMock()
    faux_tk.StringVar = FauxVar
    faux_tk.BooleanVar = FauxVar
    faux_tk.TclError = type("TclError", (Exception,), {})
    faux_tk.Tk.return_value.winfo_screenwidth.return_value = 1920
    faux_tk.Tk.return_value.winfo_screenheight.return_value = 1080
    messagebox = MagicMock()
    monkeypatch.setattr(gui, "sv_ttk", None, raising=False)
    for nom, valeur in (("tk", faux_tk), ("ttk", MagicMock()), ("filedialog", MagicMock()), ("messagebox", messagebox), ("tkfont", MagicMock())):
        monkeypatch.setattr(gui, nom, valeur, raising=False)

    def construire(app):
        fen = gui.Fenetre(app)

        def direct(travail, suite, sur_erreur=None, bloquer=True):
            try:
                resultat = travail()
            except HpError as e:
                if not (sur_erreur and sur_erreur(e)):
                    messagebox.showerror("hpsync", str(e))
                return
            suite(resultat)

        monkeypatch.setattr(fen, "_en_fond", direct)
        fen.messagebox = messagebox
        return fen

    return construire


def test_fenetre_premiere_installation(ouvrir, app, tmp_path):
    fen = ouvrir(app)
    assert fen.page == "lien"
    fen.lien.set(LIEN)
    fen._valider_lien()
    assert fen.page == "cours" and len(fen.cases) == 6

    fen.cases["XX-LG201-AL1"].set(False)
    fen.cases["XX-LG202-NL1"].set(False)
    fen._valider_cours()
    assert fen.page == "agenda"

    fen.cible.set("fichier")
    fen.fichier.set(str(tmp_path / "horaire.ics"))
    fen._valider_agenda()
    assert fen.page == "accueil" and app.configuree and fen.lien.get() == ""

    fen._lancer(False)
    assert "événements écrits" in fen.sortie.insert.call_args.args[1]
    assert "Allemand" not in (tmp_path / "horaire.ics").read_text()


def test_fenetre_refuse_zero_cours(ouvrir, app):
    fen = ouvrir(app)
    fen.lien.set(LIEN)
    fen._valider_lien()
    fen._tout(False)
    fen._valider_cours()
    assert fen.page == "cours"
    fen.messagebox.showinfo.assert_called_once()


def test_fenetre_lien_invalide_affiche_l_erreur(ouvrir, app):
    fen = ouvrir(app)
    fen.lien.set("ftp://pas-http.example.test/x")
    fen._valider_lien()
    assert fen.page == "lien"
    fen.messagebox.showerror.assert_called_once()


def test_fenetre_deja_configuree_s_ouvre_sur_l_accueil_et_modifie_les_cours(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    assert fen.page == "accueil"
    fen._aller("cours")  # charge les cours avec le lien déjà enregistré
    assert fen.cases["XX-LG201-AL1"].get() is False and fen.cases["XX-PR101-P101"].get() is True
    fen.cases["XX-SM301-S301"].set(False)
    fen._valider_cours()
    assert fen.page == "cours" and fen.message.get() == "Enregistré."
    assert "XX-SM301-S301" in config.load(app.chemin).exclude


def test_fenetre_trousseau_indisponible_propose_la_config(ouvrir, app, monkeypatch):
    monkeypatch.setattr(config, "store_password", lambda cfg, mdp: (_ for _ in ()).throw(keyring.errors.NoKeyringError()))
    fen = ouvrir(app)
    fen.lien.set(LIEN)
    fen._valider_lien()
    fen._valider_cours()
    fen.cible.set("apple")
    fen.utilisateur.set("etu@example.test")
    fen.agenda.set("Horaire")
    fen.mdp.set("mdp-test")
    fen.messagebox.askyesno.return_value = True
    fen._valider_agenda()
    fen.messagebox.askyesno.assert_called_once()
    assert fen.page == "accueil" and 'password = "mdp-test"' in app.chemin.read_text()


def test_fenetre_active_la_mise_a_jour_automatique(ouvrir, app, tmp_path, monkeypatch):
    appels = []
    monkeypatch.setattr(gui.auto, "activer", lambda chemin, minutes: appels.append(minutes))
    monkeypatch.setattr(gui.auto, "desactiver", lambda: appels.clear())
    monkeypatch.setattr(gui.auto, "etat", lambda: appels[-1] if appels else None)
    monkeypatch.setattr(config, "store_password", lambda cfg, mdp: None)
    gui.charger_flux(app, LIEN)
    gui.choisir_cours(app, [])
    gui.enregistrer_agenda(app, {"cible": "apple", "caldav": {"username": "etu@example.test", "calendar": "Horaire", "password": "x"}})
    fen = ouvrir(gui.Appli(app.chemin))
    assert fen.auto_statut.get() == "Désactivée"
    fen.freq.set("Toutes les 2 heures")
    fen.auto_actif.set(True)
    fen._auto_basculer()
    assert appels == [120] and fen.auto_statut.get() == "Activée"
    fen.auto_actif.set(False)
    fen._auto_basculer()
    assert fen.auto_statut.get() == "Désactivée"


def test_fenetre_ajoute_modifie_et_supprime_une_seance(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    saisie = {"name": "Programmation 3", "date": "14/12/2026", "start": "08:15", "end": "10:15", "location": "", "teacher": ""}
    fen._enregistrer_manuel(None, saisie)
    assert fen.message.get() == "Enregistré." and len(fen.app.data["manual"]) == 1
    fen._enregistrer_manuel(None, {**saisie, "end": "07:00"})  # refusé, rien ne change
    fen.messagebox.showerror.assert_called_once()
    assert len(fen.app.data["manual"]) == 1
    fen._enregistrer_manuel(0, {**saisie, "name": "Programmation 3 bis"})
    assert fen.app.data["manual"][0]["name"] == "Programmation 3 bis"
    fen.table.selection.return_value = ("0",)
    fen.messagebox.askyesno.return_value = True
    fen._supprimer_manuel()
    assert fen.app.data["manual"] == [] and "manual" not in app.chemin.read_text()


def test_fenetre_enchaine_les_seances_du_meme_cours(ouvrir, app, tmp_path, monkeypatch):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    rouvert = []
    monkeypatch.setattr(fen, "_dialogue_manuel", lambda index, reprise=None: rouvert.append((index, reprise)))
    saisie = {"name": "Réseaux", "date": "14/12/2026", "start": "08:15", "end": "10:15", "location": "A.2.01", "teacher": "Moreels"}
    fen._enregistrer_manuel(None, saisie, suite=True)
    # tout est gardé pour la séance suivante, sauf la date
    assert rouvert == [(None, {"name": "Réseaux", "start": "08:15", "end": "10:15", "location": "A.2.01", "teacher": "Moreels"})]
    fen._enregistrer_manuel(None, {**saisie, "date": "21/12/2026", "end": "07:00"}, suite=True)  # refusée : on ne rouvre pas
    assert len(rouvert) == 1 and len(fen.app.data["manual"]) == 1


def test_fenetre_page_alertes(ouvrir, app, tmp_path, monkeypatch, alertes_isolees):
    from hpsync import notify

    installer(app, tmp_path)
    monkeypatch.setattr(notify.keyring, "set_password", lambda *a: None)
    fen = ouvrir(gui.Appli(app.chemin))
    fen._maj_alertes()
    assert fen.al_bulle.get() is True and fen.al_mail.get() is False
    fen.al_mail.set(True)
    fen.al_user.set("etu.exemple@gmail.com")
    fen.al_mdp.set("secret")
    assert "Gardé ensuite" in (fen._maj_info_mdp() or fen.al_mdp_info.get())
    fen._valider_alertes()
    assert "Laissez vide pour le garder" in fen.al_mdp_info.get()
    assert fen.message.get() == "Enregistré." and fen.al_mdp.get() == ""
    notif = config.load(app.chemin).notif
    assert (notif["smtp_serveur"], notif["smtp_port"], notif["mail_a"]) == ("smtp.gmail.com", 587, "etu.exemple@gmail.com")
    fen.al_user.set("etu@example.test")  # pas Gmail : refusé, la config ne bouge pas
    fen._valider_alertes()
    fen.messagebox.showerror.assert_called()
    assert config.load(app.chemin).notif["smtp_utilisateur"] == "etu.exemple@gmail.com"
    fen.al_user.set("etu.exemple@gmail.com")
    fen._essai_mail()
    assert fen.message.get().startswith("Mail de test envoyé à etu.exemple@gmail.com")
    assert alertes_isolees["mails"]
    fen._essai_bulle()
    assert fen.message.get().startswith("Test envoyé") and alertes_isolees["bulles"][0][1] == "Test de notification"


def test_les_lignes_des_tableaux_sont_plus_hautes_que_la_police(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    gui.tkfont.nametofont.return_value.copy.return_value.metrics.return_value = 22  # hauteur d'une ligne de texte
    ouvrir(gui.Appli(app.chemin))
    appels = [c for c in gui.ttk.Style.return_value.configure.call_args_list if c.args and c.args[0] == "Treeview" and "rowheight" in c.kwargs]
    assert appels and appels[0].kwargs["rowheight"] >= 22 + 12  # sinon le texte est coupé, comme sur la capture


# tableau de bord, statistiques, liste des cours


def test_statistiques_de_la_fenetre_utilisent_la_config(app, tmp_path):
    installer(app, tmp_path)
    st = gui.statistiques(app, date(2026, 12, 1))
    assert st["seances"] == 6  # Allemand et Néerlandais décochés à l'installation


def test_la_liste_du_flux_porte_le_nombre_de_seances(app):
    lignes = gui.charger_flux(app, LIEN)
    reseaux = next(c for c in lignes if c["nom"] == "Réseaux")
    assert reseaux["seances"] == 2 and reseaux["evenement"] is False  # un cours avec un code n'est jamais une activité
    assert [c["seances"] for c in lignes] == sorted((c["seances"] for c in lignes), reverse=True)


def test_tableau_de_bord_sans_historique(app, tmp_path):
    installer(app, tmp_path)
    t = gui.tableau_de_bord()
    assert t["derniere"] == "jamais" and t["dernier_changement"] == "aucun"
    assert t["etat"] == "" and t["detail"] == "" and "options" not in t  # rien à dire tant qu'il n'y a pas eu de passage


def test_tableau_de_bord_apres_des_passages(app, tmp_path):
    installer(app, tmp_path)
    activite.enregistrer("export", {"etat": "ok", "crees": 1, "modifies": 2, "supprimes": 0})
    activite.enregistrer("export", {"etat": "erreur", "message": "lien refusé"})
    t = gui.tableau_de_bord()
    assert "passages" not in t and "changements" not in t
    assert t["etat"] == "Échec" and t["detail"] == "lien refusé" and t["derniere"] == "à l'instant"
    assert t["dernier_changement"] == "à l'instant"


def test_la_fenetre_a_un_onglet_statistiques(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    fen.page = "accueil"
    fen._maj_nav()
    assert list(fen.nav) == ["accueil", "cours", "mots", "stats", "manuel", "alertes", "agenda", "apparence", "lien", "maj"]
    assert "stats" in fen.pages


def test_page_statistiques_charge_puis_remplit(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    fen.graph_avancement.winfo_width.return_value = 400
    assert fen.app.events is None
    fen._aller("stats")
    assert fen.app.events is not None
    assert fen.stat_resume.get().startswith("6 séances au total, 12 h, 4 cours")
    assert fen.stat_tuiles["examen"][0].get() == "2 à venir" and fen.stat_tuiles["examen"][1].get() == "dès le 17/12"
    assert fen.stat_tuiles["avenir"][0].get().endswith("séances")
    assert fen.donnees_graphes["avancement"] and fen.libres_texte.get().startswith("Jours sans cours")


def test_actualiser_les_statistiques_recharge_l_horaire(ouvrir, app, tmp_path, monkeypatch):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    fen.graph_avancement.winfo_width.return_value = 400
    appels = []
    monkeypatch.setattr(gui, "charger_evenements", lambda a: appels.append(1) or setattr(a, "events", []))
    fen._charger_stats()
    assert appels == [1] and fen.stat_resume.get().startswith("0 séance au total")


def test_tableau_de_bord_de_la_fenetre_se_met_a_jour_apres_un_passage(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    assert fen.tuiles["derniere"][0].get() == "jamais"
    fen._lancer(False)
    assert fen.tuiles["derniere"][0].get() == "à l'instant"
    assert "Première synchronisation" in fen.tuiles["derniere"][1].get() or "Mise à jour réussie" in fen.tuiles["derniere"][1].get()


COURS_DEMO = [
    {"key": "a", "nom": "Réseaux", "coche": True, "nouveau": False, "seances": 5, "labos": 2, "evenement": False, "prochaine": date(2026, 12, 14)},
    {"key": "b", "nom": "Soirée", "coche": False, "nouveau": True, "seances": 1, "evenement": True, "prochaine": None},
]


@pytest.fixture
def app_labos(app):
    app.data = {"filter": {"labo_minutes": 240}}  # l'étudiant a choisi de repérer les labos
    return app


def test_la_page_des_cours_est_un_tableau_avec_seances_labos_et_genre(ouvrir, app_labos):
    app = app_labos
    fen = ouvrir(app)
    fen._remplir_cours(COURS_DEMO)
    assert list(fen.cases) == ["a", "b"]
    table = fen.table_mes_cours
    table.insert.assert_any_call("", "end", iid="a", values=("\u2611", "Réseaux", 5, 2, "14/12", "Cours  \u25be", ""), tags=())
    table.insert.assert_any_call("", "end", iid="b", values=("\u2610", "Soirée   (nouveau)", 1, "", "", "Événement  \u25be", ""), tags=("alterne", "decoche"))
    assert {k: v.get() for k, v in fen.genres.items()} == {"a": "Cours", "b": "Événement"}


def _clic(fen, cle, colonne):
    table = fen.table_mes_cours
    table.identify_region.return_value = "cell"
    table.identify_row.return_value = cle
    table.identify_column.return_value = colonne
    return fen._clic_cours(SimpleNamespace(x=5, y=5, x_root=5, y_root=5))


def test_un_clic_sur_la_case_coche_ou_decoche_la_ligne(ouvrir, app_labos):
    fen = ouvrir(app_labos)
    fen._remplir_cours(COURS_DEMO)
    assert _clic(fen, "a", "#1") == "break" and fen.cases["a"].get() is False
    fen.table_mes_cours.item.assert_called_with("a", values=("\u2610", "Réseaux", 5, 2, "14/12", "Cours  \u25be", ""), tags=("decoche",))
    _clic(fen, "a", "#1")
    assert fen.cases["a"].get() is True
    assert _clic(fen, "a", "#2") is None  # le nom n'est pas cliquable


def test_un_clic_sur_le_genre_ouvre_le_menu_et_le_choix_est_pris_en_compte(ouvrir, app_labos):
    fen = ouvrir(app_labos)
    fen._remplir_cours(COURS_DEMO)
    assert _clic(fen, "a", "#6") == "break"
    gui.tk.Menu.return_value.tk_popup.assert_called_once()
    fen._choisir_genre("a", gui.SANS_LABO)
    assert fen.genres["a"].get() == gui.SANS_LABO
    assert fen.table_mes_cours.item.call_args.kwargs["values"][5] == "Cours sans labo  \u25be"


def test_sans_reperage_des_labos_la_page_n_en_parle_pas(ouvrir, app):
    fen = ouvrir(app)
    assert fen.labos is False and gui.SANS_LABO not in fen.genres_possibles
    assert [c[0] for c in gui.colonnes_cours(False)] == ["suivi", "nom", "seances", "prochaine", "genre", "vide"]
    assert "labos" in [c[0] for c in gui.colonnes_cours(True)]
    fen._remplir_cours(COURS_DEMO)
    fen.table_mes_cours.insert.assert_any_call("", "end", iid="a", values=("\u2611", "Réseaux", 5, "14/12", "Cours  \u25be", ""), tags=())
    assert _clic(fen, "a", "#5") == "break"  # sans la colonne des labos, le genre est la 5e colonne
    assert _clic(fen, "a", "#6") is None
    assert "labos" not in fen.stat_tuiles and {"avenir", "semaine", "examen"} <= set(fen.stat_tuiles)


def test_avec_reperage_des_labos_la_page_les_montre(ouvrir, app_labos):
    fen = ouvrir(app_labos)
    assert fen.labos is True and gui.SANS_LABO in fen.genres_possibles and "labos" in fen.stat_tuiles


def test_tout_decocher_met_le_tableau_a_jour(ouvrir, app_labos):
    fen = ouvrir(app_labos)
    fen._remplir_cours(COURS_DEMO)
    fen._tout(False)
    assert not any(v.get() for v in fen.cases.values())
    fen.table_mes_cours.insert.assert_any_call("", "end", iid="a", values=("\u2610", "Réseaux", 5, 2, "14/12", "Cours  \u25be", ""), tags=("decoche",))


def test_la_ligne_survolee_est_surlignee_puis_retablie(ouvrir, app):
    fen = ouvrir(app)
    fen._remplir_cours(COURS_DEMO)
    fen.table_mes_cours.identify_row.return_value = "b"
    fen._survol_cours(SimpleNamespace(x=1, y=1))
    assert fen.survol == "b" and "survol" in fen.table_mes_cours.item.call_args.kwargs["tags"]
    fen._survol_cours(None)
    assert fen.survol is None and "survol" not in fen.table_mes_cours.item.call_args.kwargs["tags"]


def test_choisir_cours_note_seulement_ce_qui_contredit_le_classement_automatique(app, tmp_path):
    gui.charger_flux(app, LIEN)
    assert app.defauts["XX-PR101-P101"] is False  # un code de matière : un cours
    gui.choisir_cours(app, [], genres={"XX-PR101-P101": gui.EVENEMENT})
    assert app.data["filter"]["evenements"] == ["XX-PR101-P101"] and "cours" not in app.data["filter"]
    gui.choisir_cours(app, [], genres={"XX-PR101-P101": gui.COURS})
    assert "evenements" not in app.data["filter"]
    gui.choisir_cours(app, [], genres={"XX-PR101-P101": gui.SANS_LABO})
    assert app.data["filter"]["sans_labo"] == ["XX-PR101-P101"] and "evenements" not in app.data["filter"]
    gui.choisir_cours(app, [])  # None : le classement déjà enregistré est conservé
    assert app.data["filter"]["sans_labo"] == ["XX-PR101-P101"]
    with pytest.raises(HpError, match="inconnue"):
        gui.choisir_cours(app, [], genres={"INCONNU": gui.COURS})
    with pytest.raises(HpError, match="inconnue"):
        gui.choisir_cours(app, [], genres={"XX-PR101-P101": "Autre"})


def test_le_classement_est_ecrit_et_relu(app, tmp_path):
    installer(app, tmp_path)
    gui.choisir_cours(app, ["XX-LG201-AL1", "XX-LG202-NL1"], genres={"XX-SM301-S301": gui.EVENEMENT, "XX-PR101-P101": gui.SANS_LABO})
    cfg = config.load(app.chemin)
    assert cfg.as_event == {"XX-SM301-S301"} and cfg.no_labs == {"XX-PR101-P101"}
    lignes = gui._lignes(app)
    assert next(r for r in lignes if r["nom"] == "Séminaire")["evenement"] is True


def test_fenetre_enregistre_le_choix_cours_ou_evenement(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    fen._aller("cours")
    cle = next(k for k, v in fen.genres.items() if "SM301" in k)
    fen.genres[cle].set("Événement")
    fen._valider_cours()
    assert config.load(app.chemin).as_event == {cle}


def test_dans():
    assert gui.dans(5, True) == "en cours" and gui.dans(25) == "dans 25 min" and gui.dans(185) == "dans 3 h 05"
    assert gui.dans(24 * 60) == "dans 1 jour" and gui.dans(4 * 24 * 60 + 30) == "dans 4 jours"


class Toile:
    """Une toile qui note ce qu'on y dessine."""

    def __init__(self):
        self.textes, self.traits, self.hauteur = [], [], None

    def delete(self, *_):
        self.textes, self.traits = [], []

    def create_text(self, x, y, **options):
        self.textes.append((x, y, options))

    def create_line(self, x0, y0, x1, y1, **options):
        self.traits.append((x0, x1, y0, options))

    def configure(self, **options):
        self.hauteur = options.get("height", self.hauteur)


def _sept_pixels_par_lettre(texte):
    return 7 * len(texte)


COURS_AVANCEMENT = [
    {"nom": "Sécurité applicative", "heures": 45.8, "faites": 39.0, "pct": 85},
    {"nom": "Un intitulé de cours vraiment beaucoup trop long pour la colonne des noms", "heures": 7.3, "faites": 5.5, "pct": 75},
    {"nom": "Terminé", "heures": 2.0, "faites": 2.0, "pct": 100},
    {"nom": "Pas commencé", "heures": 2.0, "faites": 0.0, "pct": 0},
]


def _avancement(largeur=1000, lignes=COURS_AVANCEMENT):
    toile = Toile()
    gui.avancement(toile, lignes, largeur, _sept_pixels_par_lettre)
    return toile


def test_avancement_sans_donnees_ne_dessine_rien():
    toile = Toile()
    gui.avancement(toile, [], 800, _sept_pixels_par_lettre)
    assert toile.textes == [] and toile.traits == [] and toile.hauteur is None


def test_avancement_garde_la_colonne_des_noms_et_raccourcit_les_longs_intitules():
    toile = _avancement()
    noms = [t for x, y, t in toile.textes if x == 0]
    assert [n["text"] for n in noms][0] == "Sécurité applicative"
    long = noms[1]["text"]
    assert long.endswith("\u2026") and 7 * len(long) <= 400  # pas plus de 40 % de la largeur
    pistes = [x0 for x0, _x1, _y, o in toile.traits if o["fill"] == gui.C.passe]
    assert len(set(pistes)) == 1  # toutes les barres partent du même point
    assert pistes[0] > max(7 * len(n["text"]) for n in noms)  # et après le nom le plus large


def test_avancement_aligne_les_chiffres_a_droite():
    toile = _avancement()
    heures = [(x, o) for x, y, o in toile.textes if " / " in o["text"]]
    pourcents = [(x, o) for x, y, o in toile.textes if o["text"].endswith(" %")]
    assert len(heures) == len(pourcents) == 4
    assert {x for x, _ in pourcents} == {1000} and {o["anchor"] for _, o in pourcents + heures} == {"e"}
    assert len({x for x, _ in heures}) == 1 and heures[0][0] < 1000
    fins_de_piste = {x1 for _x0, x1, _y, o in toile.traits if o["fill"] == gui.C.passe}
    assert max(fins_de_piste) < heures[0][0] - 7 * len("39 / 45,8 h")  # la barre ne touche jamais les chiffres


def test_avancement_colore_le_termine_et_n_affiche_rien_pour_zero():
    toile = _avancement()
    couleurs = [o["fill"] for _x0, _x1, _y, o in toile.traits]
    assert couleurs.count(gui.C.passe) == 4  # une piste par cours
    assert couleurs.count(gui.C.bleu) == 2 and couleurs.count(gui.C.vert) == 1  # 85 % et 75 % en bleu, 100 % en vert, 0 % sans remplissage


def test_avancement_remplit_la_part_faite_sans_depasser_la_piste():
    toile = _avancement(lignes=[{"nom": "A", "heures": 8.0, "faites": 4.0, "pct": 50}, {"nom": "B", "heures": 100.0, "faites": 1.0, "pct": 1}, {"nom": "C", "heures": 2.0, "faites": 3.0, "pct": 150}])
    pistes = [t for t in toile.traits if t[3]["fill"] == gui.C.passe]
    remplis = [t for t in toile.traits if t[3]["fill"] != gui.C.passe]
    rayon = gui.EPAISSEUR // 2
    debut, fin = pistes[0][0], pistes[0][1]
    moitie = remplis[0][1]
    assert abs((moitie + rayon) - (debut - rayon + (fin - debut + 2 * rayon) / 2)) < 2  # la moitié de la piste, aux bouts arrondis près
    assert remplis[1][1] - remplis[1][0] >= 0  # 1 % reste visible
    assert all(r[1] <= p[1] for r, p in zip(remplis, pistes, strict=True))  # même 150 % ne dépasse pas la piste


def test_avancement_s_adapte_a_la_largeur_et_a_la_hauteur():
    etroit, large = _avancement(700), _avancement(1600)
    fin = lambda toile: max(x1 for _x0, x1, _y, o in toile.traits if o["fill"] == gui.C.passe)  # noqa: E731
    assert fin(large) > fin(etroit)
    assert large.hauteur == len(COURS_AVANCEMENT) * gui.PAS_BARRE + 16


def test_avancement_tient_dans_une_fenetre_tres_etroite():
    toile = _avancement(200)  # ne plante pas, la piste garde une longueur minimale
    pistes = [(x0, x1) for x0, x1, _y, o in toile.traits if o["fill"] == gui.C.passe]
    assert all(x1 - x0 >= 60 - gui.EPAISSEUR for x0, x1 in pistes)


def test_nettete_windows_ne_fait_rien_ailleurs_et_ne_plante_pas(monkeypatch):
    monkeypatch.setattr(gui.sys, "platform", "linux")
    gui.nettete_windows()
    monkeypatch.setattr(gui.sys, "platform", "win32")  # sans ctypes.windll (Linux) : l'erreur est absorbée
    gui.nettete_windows()


def test_console_tolerante_remplace_au_lieu_de_planter(capsys):
    from hpsync import cli

    class Etroit:
        def reconfigure(self, **kw):
            self.kw = kw

    faux = Etroit()
    import sys

    ancien = sys.stdout
    sys.stdout = faux
    try:
        cli.console_tolerante()
    finally:
        sys.stdout = ancien
    assert faux.kw == {"errors": "replace"}


def test_lanceur_sans_console_affiche_l_erreur_dans_une_boite(ouvrir, monkeypatch):  # `ouvrir` met en place le faux tkinter
    def echec(args):
        raise HpError("pas d'affichage")

    monkeypatch.setattr(gui, "run", echec)
    assert gui.main() == 1
    gui.messagebox.showerror.assert_called_once_with("hpsync", "pas d'affichage")
    monkeypatch.setattr(gui, "run", lambda args: None)
    assert gui.main() == 0


def test_une_seule_page_est_affichee_a_la_fois(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    fen.pages = {nom: MagicMock() for nom in fen.pages}  # le faux ttk rend le même objet pour toutes les pages
    fen._aller("agenda")
    assert fen.pages["agenda"].grid.called and not fen.pages["agenda"].grid_remove.called
    assert all(p.grid_remove.called and not p.grid.called for n, p in fen.pages.items() if n != "agenda")


def test_page_mise_a_jour_propose_la_nouvelle_version_et_l_installe(ouvrir, app, tmp_path, monkeypatch):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    assert "maj" in fen.pages and fen.maj_tag is None
    monkeypatch.setattr(gui.maj, "derniere_version", lambda: "v9.0.0")
    monkeypatch.setattr(gui.maj, "installation_geree", lambda: True)
    fen._verifier_maj()
    assert fen.maj_etat.get() == "Nouvelle version disponible : 9.0.0" and fen.btn_maj.pack.called
    fen.messagebox.askyesno.return_value = True
    monkeypatch.setattr(gui.maj, "installer", lambda etiquette: etiquette.lstrip("v"))
    fen._installer_maj()
    assert fen.maj_etat.get() == "Version 9.0.0 installée." and "rouvrez" in fen.message.get()


def test_page_mise_a_jour_a_jour_ou_installation_manuelle(ouvrir, app, tmp_path, monkeypatch):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    monkeypatch.setattr(gui.maj, "derniere_version", lambda: "v" + gui.__version__)
    fen._verifier_maj()
    assert fen.maj_etat.get() == "Vous avez la dernière version."
    monkeypatch.setattr(gui.maj, "derniere_version", lambda: "v9.0.0")
    monkeypatch.setattr(gui.maj, "installation_geree", lambda: False)
    fen.btn_maj = MagicMock()  # le faux ttk rend le même objet pour tous les boutons
    fen._verifier_maj()
    assert "install" in fen.message.get() and not fen.btn_maj.pack.called


def test_page_mise_a_jour_refus_de_l_utilisateur_n_installe_rien(ouvrir, app, tmp_path, monkeypatch):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    fen.maj_tag = "v9.0.0"
    fen.messagebox.askyesno.return_value = False
    monkeypatch.setattr(gui.maj, "installer", lambda e: pytest.fail("ne doit pas être appelé"))
    fen._installer_maj()


def test_fenetre_lien_http_est_accepte_avec_un_avertissement(ouvrir, app):
    fen = ouvrir(app)
    fen.lien.set("http://hp.example.test/x?icalsecurise=FAUXJETON")
    fen._valider_lien()
    assert fen.page == "cours"
    fen.messagebox.showwarning.assert_called_once()
    assert "FAUXJETON" not in str(fen.messagebox.showwarning.call_args)


# ---- page Mots-clés : ignorer des séances par mot-clé


def _installee(app, tmp_path):
    installer(app, tmp_path, exclure=())
    return app


def test_apercu_d_une_regle_compte_ce_qu_elle_ignorerait(app, tmp_path):
    _installee(app, tmp_path)
    n, total, exemples = gui.apercu_regle(app, {"mot": "Capsule vidéo", "cours": "XX-PR101-P101", "sauf_si": ""})
    assert (n, len(exemples), total) == (1, 1, 2)  # 2 séances de Programmation, une seule en capsule
    assert gui.apercu_regle(app, {"mot": "motquinexistepas"})[0] == 0
    with pytest.raises(HpError):
        gui.apercu_regle(app, {"mot": ""})
    assert not app.data.get("ignorer")  # un aperçu ne change rien


def test_ajouter_et_retirer_une_regle_ecrit_la_config(app, tmp_path):
    _installee(app, tmp_path)
    gui.sauver_regle(app, {"mot": "Capsule vidéo", "cours": "XX-PR101-P101", "sauf_si": ""})
    relu = config.load(app.chemin)
    assert relu.ignorer == [{"mot": "Capsule vidéo", "cours": "XX-PR101-P101", "sauf_si": ""}]
    gui.lancer(app, False)  # l'agenda produit n'a plus la séance ignorée
    ecrit = (tmp_path / "horaire.ics").read_text(encoding="utf-8")
    assert "Capsule" not in ecrit and "Programmation" in ecrit
    with pytest.raises(HpError, match="deux fois"):
        gui.sauver_regle(app, {"mot": "Capsule vidéo", "cours": "XX-PR101-P101", "sauf_si": ""})
    gui.supprimer_regle(app, 0)
    assert config.load(app.chemin).ignorer == [] and "[[ignorer]]" not in app.chemin.read_text(encoding="utf-8")


def test_une_regle_change_les_statistiques(app, tmp_path):
    _installee(app, tmp_path)
    avant = gui.statistiques(app, date(2026, 12, 1))
    gui.sauver_regle(app, {"mot": "Capsule vidéo", "cours": "", "sauf_si": ""})
    apres = gui.statistiques(app, date(2026, 12, 1))
    assert apres["seances"] == avant["seances"] - 1


def test_la_page_mots_cles_liste_les_regles_avec_leur_effet(ouvrir, app, tmp_path, monkeypatch):
    _installee(app, tmp_path)
    gui.sauver_regle(app, {"mot": "Capsule vidéo", "cours": "XX-PR101-P101", "sauf_si": ""})
    gui.sauver_regle(app, {"mot": "TD1", "cours": "", "sauf_si": "Théorie"})
    fen = ouvrir(gui.Appli(app.chemin))
    fen.app.events = app.events
    vus = []
    monkeypatch.setattr(fen, "_remplir_table", lambda table, lignes: vus.append(lignes))
    fen._remplir_mots()
    (lignes,) = vus
    assert lignes[0][:3] == ("Capsule vidéo", "Programmation", "") and lignes[0][3] == 1
    assert lignes[1][:3] == ("TD1", "Tous les cours", "Théorie") and lignes[1][3] > 1


def test_la_page_mots_cles_charge_l_horaire_si_besoin(ouvrir, app, tmp_path):
    _installee(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    assert fen.app.events is None
    fen._aller("mots")
    assert fen.page == "mots" and fen.app.events is not None


def test_dialogue_d_une_regle_et_texte_d_apercu(ouvrir, app, tmp_path):
    _installee(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    fen._aller("mots")
    fen._dialogue_regle()  # s'ouvre sans erreur
    assert "Tapez un mot" in fen._texte_apercu({"mot": ""})
    assert "Aucune séance ne contient" in fen._texte_apercu({"mot": "motquinexistepas"})
    assert "1 séance sur 2 serait ignorée" in fen._texte_apercu({"mot": "Capsule vidéo", "cours": "XX-PR101-P101"})
    assert "séances sur 8 seraient ignorées" in fen._texte_apercu({"mot": "TD1"})
    assert "Toutes les séances" in fen._texte_apercu({"mot": "Allemand", "cours": "XX-LG201-AL1"})
    assert "60" in fen._texte_apercu({"mot": "x" * 61})


def test_enregistrer_et_supprimer_une_regle_depuis_la_page(ouvrir, app, tmp_path):
    _installee(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    fen._aller("mots")
    fenetre = MagicMock()
    fen._enregistrer_regle({"mot": "", "cours": "", "sauf_si": ""}, fenetre)
    fen.messagebox.showerror.assert_called_once()
    fenetre.destroy.assert_not_called()
    fen._enregistrer_regle({"mot": "Capsule vidéo", "cours": "XX-PR101-P101", "sauf_si": ""}, fenetre)
    fenetre.destroy.assert_called_once()
    assert len(config.load(app.chemin).ignorer) == 1 and fen.message.get() == "Enregistré."
    fen.table_mots = MagicMock()
    fen.table_mots.selection.return_value = ()
    fen._supprimer_regle()
    fen.messagebox.showinfo.assert_called()
    fen.table_mots.selection.return_value = ("I001",)
    fen.table_mots.index.return_value = 0
    fen._supprimer_regle()
    assert config.load(app.chemin).ignorer == [] and fen.message.get() == "Supprimé."


# ---- apparence : barre latérale, cartes, tuiles, tableaux vides


def _barre_distincte(fen):
    """Chaque élément de la barre latérale devient un faux widget à part, pour voir où il est placé."""
    fen.nav_cadres = {nom: MagicMock() for nom in fen.nav}
    fen.nav = {nom: MagicMock() for nom in fen.nav}
    fen.nav_titres = {titre: MagicMock() for titre in fen.nav_titres}
    return fen


def _texte_pose(widget):
    return next(c.kwargs["text"] for c in widget.configure.call_args_list if "text" in c.kwargs)


def _lignes_barre(fen):
    lignes = {nom: c.grid.call_args.kwargs["row"] for nom, c in fen.nav_cadres.items() if c.grid.called}
    lignes.update({titre: w.grid.call_args.kwargs["row"] for titre, w in fen.nav_titres.items() if w.grid.called})
    return sorted(lignes, key=lignes.get)


def test_la_barre_laterale_range_les_pages_par_section(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = _barre_distincte(ouvrir(gui.Appli(app.chemin)))
    fen._maj_nav()
    assert _lignes_barre(fen) == ["accueil", "Horaire", "cours", "mots", "manuel", "stats", "Réglages", "alertes", "agenda", "apparence", "lien", "maj"]
    assert _texte_pose(fen.nav["accueil"]) == "Accueil" and _texte_pose(fen.nav["stats"]) == "Statistiques"


def test_la_barre_laterale_de_l_installation_est_numerotee(ouvrir, app):
    fen = _barre_distincte(ouvrir(app))
    fen._maj_nav()
    assert _lignes_barre(fen) == ["Installation", "lien", "cours", "agenda"]
    assert _texte_pose(fen.nav["lien"]).startswith("1")


def test_survol_de_la_barre_ne_touche_pas_la_page_ouverte(ouvrir, app, tmp_path, monkeypatch):
    installer(app, tmp_path)
    fen = ouvrir(gui.Appli(app.chemin))
    peints = []
    monkeypatch.setattr(fen, "_peindre_nav", lambda nom, etat: peints.append((nom, etat)))
    fen._survol_nav("cours", True)
    fen._survol_nav("cours", False)
    fen._survol_nav(fen.page, True)  # la page ouverte garde sa couleur
    assert peints == [("cours", "survol"), ("cours", "repos")]


def test_la_page_ouverte_est_une_pastille_grise(ouvrir, app, tmp_path):
    installer(app, tmp_path)
    fen = _barre_distincte(ouvrir(gui.Appli(app.chemin)))
    fen._peindre_nav("cours", "actif")
    assert fen.nav_cadres["cours"].configure.call_args.kwargs["bg"] == gui.C.lat_actif and fen.nav["cours"].configure.call_args.kwargs["bg"] == gui.C.lat_actif
    fen._peindre_nav("cours", "repos")
    assert fen.nav_cadres["cours"].configure.call_args.kwargs["bg"] == gui.C.lateral


def test_une_tuile_donne_une_valeur_et_un_detail(ouvrir, app):
    fen = ouvrir(app)
    valeur, detail = fen._tuile(MagicMock(), 0, "Titre")
    valeur.set("8 séances")
    assert valeur.get() == "8 séances" and detail.get() == ""


def test_un_tableau_vide_affiche_une_explication(ouvrir, app):
    fen = ouvrir(app)
    indice = MagicMock()
    fen._montrer_vide(indice, True)
    indice.place.assert_called_once()
    fen._montrer_vide(indice, False)
    indice.place_forget.assert_called_once()


def test_la_page_des_cours_ajoutes_montre_l_explication_seulement_si_vide(ouvrir, app):
    fen = ouvrir(app)
    fen.vide_manuel = MagicMock()
    fen.app.data = {"manual": []}
    fen._maj_table()
    fen.vide_manuel.place.assert_called_once()
    fen.app.data = {"manual": [{"id": "1", "name": "Karaté", "date": "2026-12-16", "start": "18:00", "end": "19:30", "location": "", "teacher": ""}]}
    fen._maj_table()
    fen.vide_manuel.place_forget.assert_called_once()
