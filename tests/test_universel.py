"""L'appli ne suppose pas un établissement : liens, codes de matière, examens, laboratoires, mail."""

from datetime import UTC, datetime, timedelta

import pytest

from hpsync import clean, config, courses, feed, gui, stats
from hpsync.errors import HpError
from hpsync.parse import Event, anonymiser

from conftest import FIXTURES, lire

URL = {"feed": {"url": "https://hp.example.test/x"}}


def seance(matiere, jour=14, heures=2, type_="Cours", memo=""):
    debut = datetime(2026, 12, jour, 8, 0, tzinfo=UTC)
    return Event(
        uid=anonymiser(f"{matiere}-{jour}-{type_}"),
        start=debut,
        end=debut + timedelta(hours=heures),
        summary=matiere,
        location="",
        fields={"matiere": matiere, "type": type_, "memo": memo},
    )


@pytest.mark.parametrize(
    "saisi,attendu",
    [
        ("webcal://hp.example.test/ical?a=1", "https://hp.example.test/ical?a=1"),
        ("WEBCAL://hp.example.test/x", "https://hp.example.test/x"),
        ("webcals://hp.example.test/x", "https://hp.example.test/x"),
        ("  https://hp.example.test/x  ", "https://hp.example.test/x"),
        ("http://hp.example.test/x", "http://hp.example.test/x"),
    ],
)
def test_lien_webcal_est_lu_comme_https(saisi, attendu):
    assert config.normaliser_lien(saisi) == attendu
    assert config.from_dict({"feed": {"url": saisi}}).url == attendu.strip()


def test_lien_webcal_charge_le_flux_en_https(tmp_path, monkeypatch):
    vus = []
    brut = (FIXTURES / "feed_anonymise.ics").read_bytes()
    monkeypatch.setattr(feed, "fetch", lambda url, **kw: vus.append(url) or (brut, {}))
    appli = gui.Appli(tmp_path / "config.toml")
    gui.charger_flux(appli, "webcal://hp.example.test/ical?icalsecurise=FAUX")
    assert vus == ["https://hp.example.test/ical?icalsecurise=FAUX"]
    assert appli.data["feed"]["url"].startswith("https://")


def test_lien_d_un_autre_type_reste_refuse():
    for url in ("ftp://hp.example.test/x", "webcal:/hp.example.test/x", ""):
        with pytest.raises(HpError, match="https"):
            config.from_dict({"feed": {"url": url}})


def test_flux_sans_codes_de_matiere_garde_tout_parmi_les_cours():
    events = [seance("Algèbre", 14), seance("Analyse", 15), seance("Algèbre", 16)]
    cfg = config.from_dict(URL)
    assert not courses.utilise_des_codes(events)
    assert not any(r["evenement"] for r in courses.inventory(events, cfg))
    assert courses.evenements(events, cfg) == set()
    assert not any(courses.evenement_de(e, cfg, courses.utilise_des_codes(events)) for e in events)


def test_flux_avec_codes_range_toujours_le_sans_code_parmi_les_evenements():
    events = lire("feed_anonymise.ics") + [seance("Soirée jeux", 20)]
    cfg = config.from_dict(URL)
    assert courses.utilise_des_codes(events)
    assert {r["name"] for r in courses.inventory(events, cfg) if r["evenement"]} == {"Soirée jeux"}
    # et l'étudiant garde la main
    cfg = config.from_dict({**URL, "filter": {"cours": ["Soirée jeux"]}})
    assert not any(r["evenement"] for r in courses.inventory(events, cfg))


def test_statistiques_d_un_flux_sans_codes_comptent_des_cours():
    events = [seance("Algèbre", 14), seance("Analyse", 15)]
    st = stats.calculer(events, config.from_dict(URL), aujourdhui=datetime(2026, 12, 1).date())
    assert {x["nom"] for x in st["avancement"]} == {"Algèbre", "Analyse"}


@pytest.mark.parametrize("type_,titre", [("Examen écrit", "EXAMEN écrit · Algèbre"), ("Exam", "EXAMEN · Algèbre"), ("Examination", "EXAMEN · Algèbre")])
def test_examens_reconnus_sous_plusieurs_etiquettes(type_, titre):
    ev = seance("Algèbre", type_=type_)
    assert stats.est_examen(ev)
    assert clean.title(ev, config.from_dict(URL)) == titre


def test_un_cours_n_est_pas_un_examen():
    assert not stats.est_examen(seance("Algèbre", type_="Cours"))
    assert not stats.est_examen(seance("Algèbre", type_=""))


def test_aucun_laboratoire_n_est_repere_par_defaut():
    """Dans un autre établissement, un bloc de 4 h peut être de la théorie : c'est à l'étudiant de le demander."""
    quatre_heures = seance("Réseaux", heures=4)
    cfg = config.from_dict(URL)
    assert cfg.labo_minutes == 0 and not courses.est_labo(quatre_heures, cfg)
    assert stats.genre(quatre_heures, cfg, False) == "Cours"
    (ligne,) = courses.inventory([quatre_heures], cfg)
    assert ligne["labos"] == 0
    assert stats.calculer([quatre_heures], cfg, datetime(2026, 12, 1).date())["labos"]["seances"] == 0


def test_duree_d_un_laboratoire_se_regle_et_se_desactive():
    quatre_heures = seance("Réseaux", heures=4)
    trois_heures = seance("Réseaux", jour=15, heures=3)
    assert courses.est_labo(quatre_heures, config.from_dict({**URL, "filter": {"labo_minutes": 240}}))
    sans = config.from_dict({**URL, "filter": {"labo_minutes": 0}})
    assert not courses.est_labo(quatre_heures, sans)
    trois = config.from_dict({**URL, "filter": {"labo_minutes": 180}})
    assert courses.est_labo(trois_heures, trois) and not courses.est_labo(quatre_heures, trois)
    assert stats.genre(quatre_heures, sans, False) == "Cours"


@pytest.mark.parametrize("valeur", [-1, 1441, "240", True, 2.5])
def test_duree_de_laboratoire_invalide(valeur):
    with pytest.raises(HpError, match="labo_minutes"):
        config.from_dict({**URL, "filter": {"labo_minutes": valeur}})


def test_la_duree_de_laboratoire_ne_change_pas_l_empreinte(tmp_path):
    chemin = tmp_path / "config.toml"
    empreintes = []
    for minutes in (240, 0):
        chemin.write_text(config.dump({**URL, "filter": {"labo_minutes": minutes}}), encoding="utf-8")
        chemin.chmod(0o600)
        empreintes.append(config.load(chemin).digest)
    assert empreintes[0] == empreintes[1]  # elle ne change que des chiffres, pas l'agenda


def test_aucun_nom_d_ecole_dans_le_code():
    import pathlib

    src = pathlib.Path(__file__).parent.parent / "src" / "hpsync"
    for fichier in src.glob("*.py"):
        assert "henallux" not in fichier.read_text(encoding="utf-8").lower(), fichier.name
