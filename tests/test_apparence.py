import sys
import tomllib
import types
from unittest.mock import MagicMock

import pytest

from hpsync import apparence, config, gui
from hpsync.errors import HpError

from test_gui import app, installer, ouvrir  # noqa: F401  (fixtures et assistant d'installation de la fenêtre)


@pytest.fixture(autouse=True)
def palette_claire():
    """Ces tests changent la palette de la fenêtre, qui est un état partagé : on la remet à la fin."""
    yield
    gui.choisir_palette("clair")


@pytest.fixture
def linux(monkeypatch):
    """Un Linux dont on choisit ce que répondent gsettings et kreadconfig (clé = dernier mot de la commande)."""
    monkeypatch.delenv("GTK_THEME", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    reponses = {}
    monkeypatch.setattr(apparence, "_sortie", lambda commande: reponses.get(commande[-1], ""))
    return reponses


def test_gnome_sombre(linux):
    linux["color-scheme"] = "'prefer-dark'"
    assert apparence.systeme() == "sombre"


def test_un_choix_clair_explicite_l_emporte_sur_le_nom_du_theme_gtk(linux):
    linux["color-scheme"] = "'prefer-light'"
    linux["gtk-theme"] = "'Adwaita-dark'"
    assert apparence.systeme() == "clair"


def test_ancien_gnome_sans_color_scheme_lit_le_nom_du_theme_gtk(linux):
    linux["color-scheme"] = "'default'"
    linux["gtk-theme"] = "'Yaru-dark'"
    assert apparence.systeme() == "sombre"


def test_kde_sombre(linux):
    linux["ColorScheme"] = "BreezeDark"
    assert apparence.systeme() == "sombre"


def test_gtk_theme_de_l_environnement(linux, monkeypatch):
    monkeypatch.setenv("GTK_THEME", "Adwaita:dark")
    assert apparence.systeme() == "sombre"


def test_linux_sans_aucune_reponse_reste_clair(linux):
    assert apparence.systeme() == "clair"


def test_macos(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(apparence, "_sortie", lambda commande: "Dark")
    assert apparence.systeme() == "sombre"
    monkeypatch.setattr(apparence, "_sortie", lambda commande: "")  # le thème clair n'a pas de valeur
    assert apparence.systeme() == "clair"


def test_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(apparence, "_windows", lambda: "sombre")
    assert apparence.systeme() == "sombre"


def _faux_registre(valeur=1, erreur=None):
    """Un module winreg de remplacement : le vrai n'existe que sous Windows."""
    lus = []

    class Cle:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def ouvrir_cle(racine, chemin):
        if erreur:
            raise erreur
        lus.append(chemin)
        return Cle()

    def lire(cle, nom):
        lus.append(nom)
        return valeur, 4

    return types.SimpleNamespace(HKEY_CURRENT_USER=object(), OpenKey=ouvrir_cle, QueryValueEx=lire, lus=lus)


def test_registre_windows(monkeypatch):
    for valeur, attendu in ((0, "sombre"), (1, "clair")):
        faux = _faux_registre(valeur)
        monkeypatch.setitem(sys.modules, "winreg", faux)
        assert apparence._windows() == attendu
    assert faux.lus == [r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme"]


def test_windows_sans_la_cle_du_registre_reste_clair(monkeypatch):
    """Un Windows ancien n'a pas la clé : pas de thème sombre possible, donc clair."""
    monkeypatch.setitem(sys.modules, "winreg", _faux_registre(erreur=FileNotFoundError()))
    assert apparence._windows() == "clair"


def test_une_commande_absente_en_echec_ou_trop_lente_donne_rien(monkeypatch):
    assert apparence._sortie(["commande-inexistante-hpsync"]) == ""
    assert apparence._sortie([sys.executable, "-c", "raise SystemExit(1)"]) == ""
    monkeypatch.setattr(apparence, "DELAI", 30)  # large : un poste lent (CI Windows, macOS) ne doit pas faire échouer ce cas
    assert apparence._sortie([sys.executable, "-c", "print('oui')"]) == "oui"
    monkeypatch.setattr(apparence, "DELAI", 0.2)
    assert apparence._sortie([sys.executable, "-c", "import time; time.sleep(5)"]) == ""


def test_choix_et_effectif(monkeypatch):
    monkeypatch.setattr(apparence, "systeme", lambda: "sombre")
    assert apparence.choix_valide("clair") == "clair"
    assert apparence.choix_valide("violet") == apparence.choix_valide(None) == "systeme"
    assert [apparence.effectif(c) for c in ("systeme", "clair", "sombre", "n'importe quoi")] == ["sombre", "clair", "sombre", "sombre"]


def test_la_config_lit_le_theme_et_refuse_un_theme_inconnu():
    assert config.from_dict(faire_cfg_dict()).theme == "systeme"
    assert config.from_dict(faire_cfg_dict(interface={"theme": "sombre"})).theme == "sombre"
    for mauvais in ({"theme": "violet"}, {"theme": 3}, "sombre"):
        with pytest.raises(HpError, match="interface.theme"):
            config.from_dict(faire_cfg_dict(interface=mauvais))


def test_le_theme_ne_change_pas_l_empreinte_de_la_config(tmp_path):
    def empreinte(nom, **extra):
        chemin = tmp_path / nom
        chemin.write_text(config.dump(faire_cfg_dict(**extra)), encoding="utf-8")
        chemin.chmod(0o600)
        return config.load(chemin).digest

    assert empreinte("a.toml") == empreinte("b.toml", interface={"theme": "sombre"})


def test_le_theme_survit_a_l_ecriture_de_la_config():
    texte = config.dump(faire_cfg_dict(interface={"theme": "sombre"}))
    assert tomllib.loads(texte)["interface"] == {"theme": "sombre"}


def faire_cfg_dict(**extra):
    data = {"feed": {"url": "https://hp.example.test/ical?icalsecurise=FAUXJETON"}, "output": {"timezone": "UTC"}}
    return {**data, **extra}


def test_enregistrer_apparence_ecrit_puis_efface_le_reglage_par_defaut(app, tmp_path):  # noqa: F811
    installer(app, tmp_path)
    gui.enregistrer_apparence(app, "sombre")
    assert tomllib.loads(app.chemin.read_text(encoding="utf-8"))["interface"] == {"theme": "sombre"}
    gui.enregistrer_apparence(app, "systeme")
    assert "interface" not in tomllib.loads(app.chemin.read_text(encoding="utf-8"))
    with pytest.raises(HpError, match="apparence"):
        gui.enregistrer_apparence(app, "violet")


def test_la_fenetre_suit_le_choix_et_le_systeme(ouvrir, app, tmp_path, monkeypatch):  # noqa: F811
    installer(app, tmp_path)
    monkeypatch.setattr(gui, "sv_ttk", MagicMock())
    systeme = {"mode": "clair"}
    monkeypatch.setattr(apparence, "systeme", lambda: systeme["mode"])
    fen = ouvrir(app)
    for canevas, _ in fen.graphes.values():
        canevas.winfo_width.return_value = 800
    assert fen.theme.get() == "systeme" and fen.mode == "clair" and gui.C.fond == gui.CLAIR["fond"]
    gui.sv_ttk.set_theme.assert_called_with("light")

    systeme["mode"] = "sombre"  # l'ordinateur passe en sombre : la fenêtre suit
    fen._suivre_systeme()
    assert fen.mode == "sombre" and gui.C.fond == gui.SOMBRE["fond"] and gui.C.texte == gui.SOMBRE["texte"]
    gui.sv_ttk.set_theme.assert_called_with("dark")

    fen.theme.set("clair")  # un choix explicite : retenu, et l'ordinateur ne compte plus
    fen._choisir_theme()
    assert fen.mode == "clair" and tomllib.loads(app.chemin.read_text(encoding="utf-8"))["interface"] == {"theme": "clair"}
    systeme["mode"] = "sombre"
    fen._suivre_systeme()
    assert fen.mode == "clair"


def test_un_theme_deja_applique_n_est_pas_recharge(ouvrir, app, tmp_path, monkeypatch):  # noqa: F811
    installer(app, tmp_path)
    monkeypatch.setattr(gui, "sv_ttk", MagicMock())
    monkeypatch.setattr(apparence, "systeme", lambda: "clair")
    fen = ouvrir(app)
    appels = gui.sv_ttk.set_theme.call_count
    fen._appliquer_theme()
    assert gui.sv_ttk.set_theme.call_count == appels


def test_sans_sv_ttk_seul_le_clair_existe(ouvrir, app, tmp_path):  # noqa: F811
    installer(app, tmp_path)
    gui.enregistrer_apparence(app, "sombre")
    fen = ouvrir(app)
    assert fen.mode == "clair" and gui.C.fond == "#ffffff"


def test_un_choix_impossible_a_enregistrer_reste_applique(ouvrir, app, tmp_path, monkeypatch):  # noqa: F811
    installer(app, tmp_path)
    monkeypatch.setattr(gui, "sv_ttk", MagicMock())
    monkeypatch.setattr(apparence, "systeme", lambda: "clair")
    fen = ouvrir(app)
    for canevas, _ in fen.graphes.values():
        canevas.winfo_width.return_value = 800

    def echec(*_a):
        raise OSError("disque plein")

    monkeypatch.setattr(gui, "enregistrer_apparence", echec)
    fen.theme.set("sombre")
    fen._choisir_theme()
    assert fen.mode == "sombre" and "non enregistré" in fen.message.get()
