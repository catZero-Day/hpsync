"""Ignorer des séances par mot-clé : l'autre groupe d'un cours, par exemple."""

from datetime import UTC, datetime, timedelta

import pytest

from hpsync import caldav_sync, config, courses, ics, state
from hpsync.errors import HpError
from hpsync.parse import Event, anonymiser

from conftest import FauxAgenda

URL = {"feed": {"url": "https://hp.example.test/x"}}


def seance(code, nom, jour, td="", promotion="", heure=8, type_="Cours", memo=""):
    debut = datetime(2026, 12, jour, heure, 0, tzinfo=UTC)
    return Event(
        uid=anonymiser(f"{code}-{jour}-{td}-{heure}"),
        start=debut,
        end=debut + timedelta(hours=2),
        summary=f"{code} - {nom}",
        location="",
        fields={"matiere": f"{code} - {nom}", "td": td, "promotion": promotion, "type": type_, "memo": memo},
    )


@pytest.fixture
def horaire():
    """Un cours en deux groupes (TD1 le lundi, TD2 le mardi), une séance commune aux deux, un autre cours."""
    return [
        seance("XX-PR101-P101", "Programmation", 14, td="TD1"),
        seance("XX-PR101-P101", "Programmation", 15, td="TD2"),
        seance("XX-PR101-P101", "Programmation", 16, td="TD1, TD2", heure=10),
        seance("XX-RS102-R102", "Réseaux", 15, td="TD2", heure=13),
        seance("XX-LG201-AL1", "Allemand", 17, promotion="EC-AB1-1A-G1, EC-AB1-1A-G2"),
    ]


def cfg_avec(*regles, **filtre):
    return config.from_dict({**URL, "ignorer": list(regles), "filter": filtre})


def test_mot_entier_sans_accents_ni_casse():
    texte = courses._norm("Éxamen | EC-AB1-1A-G10 | Groupe  2 | TD12")
    assert courses.contient(texte, "groupe 2") and courses.contient(texte, "GROUPE   2")
    assert courses.contient(texte, "G10") and not courses.contient(texte, "G1")
    assert not courses.contient(texte, "TD1") and courses.contient(texte, "TD12")
    assert courses.contient(texte, "examen") and not courses.contient(texte, "")


def test_ignorer_un_groupe_garde_les_seances_communes_avec_sauf_si(horaire):
    cfg = cfg_avec({"mot": "TD2", "cours": "XX-PR101-P101", "sauf_si": "TD1"})
    ignorees = [(e.subject()[1], e.start.day) for e in horaire if courses.ignoree(e, cfg)]
    assert ignorees == [("Programmation", 15)]  # ni la séance TD1, ni la commune TD1+TD2, ni Réseaux (autre cours)


def test_sans_cours_la_regle_vaut_pour_tous_les_cours(horaire):
    cfg = cfg_avec({"mot": "TD2"})
    assert {e.subject()[1] for e in horaire if courses.ignoree(e, cfg)} == {"Programmation", "Réseaux"}
    assert sum(courses.ignoree(e, cfg) for e in horaire) == 3


def test_le_mot_est_cherche_dans_les_promotions_aussi(horaire):
    cfg = cfg_avec({"mot": "EC-AB1-1A-G2"})
    assert [e.subject()[1] for e in horaire if courses.ignoree(e, cfg)] == ["Allemand"]
    assert not any(courses.ignoree(e, cfg_avec({"mot": "G"})) for e in horaire)  # un mot entier, pas une lettre


def test_seances_ajoutees_et_feries_ne_sont_jamais_ignores(horaire):
    manuel = seance("M", "Cours ajouté", 18, td="TD2")
    manuel.fields["manuel"] = "1"
    ferie = Event(uid="f", start=datetime(2026, 12, 25).date(), end=None, summary="Noël TD2", location="", fields={})
    cfg = cfg_avec({"mot": "TD2"}, include=[])
    assert not courses.ignoree(manuel, cfg) and not courses.ignoree(ferie, cfg)


def test_split_et_inventaire_retirent_les_seances_ignorees(horaire):
    cfg = cfg_avec({"mot": "TD2", "cours": "XX-PR101-P101", "sauf_si": "TD1"}, include=["XX-PR101-P101", "XX-RS102-R102", "XX-LG201-AL1"])
    gardes, nouvelles = courses.split(horaire, cfg)
    assert len(gardes) == len(horaire) - 1 and nouvelles == {}
    lignes = {r["name"]: r["count"] for r in courses.inventory(horaire, cfg)}
    assert lignes == {"Allemand": 1, "Programmation": 2, "Réseaux": 1}


def test_une_matiere_entierement_ignoree_n_est_plus_signalee_comme_nouvelle(horaire):
    cfg = cfg_avec({"mot": "TD2", "cours": "XX-RS102-R102"}, include=["XX-PR101-P101", "XX-LG201-AL1"])
    _, nouvelles = courses.split(horaire, cfg)
    assert nouvelles == {}


def test_mots_possibles_listent_les_groupes_du_flux(horaire):
    assert courses.mots_possibles(horaire) == ["EC-AB1-1A-G1", "EC-AB1-1A-G2", "TD1", "TD2"]
    cfg = cfg_avec()
    assert courses.mots_possibles(horaire, "XX-RS102-R102", cfg) == ["TD2"]


@pytest.mark.parametrize(
    "regles,message",
    [
        ([{"mot": ""}], "obligatoire"),
        ([{"mot": "x" * 61}], "60"),
        ([{"mot": "TD2"}, {"mot": "TD2"}], "deux fois"),
        ("TD2", "liste invalide"),
        (["TD2"], "chaque règle"),
        ([{"mot": "a"}] * 101, "trop longue"),
    ],
)
def test_regles_invalides(regles, message):
    with pytest.raises(HpError, match=message):
        config.from_dict({**URL, "ignorer": regles})


def test_ecriture_et_relecture_du_fichier_de_config(tmp_path):
    data = {**URL, "ignorer": [{"mot": "TD2", "cours": "XX-PR101-P101", "sauf_si": "TD1"}, {"mot": "Groupe 2"}]}
    chemin = tmp_path / "config.toml"
    chemin.write_text(config.dump(data), encoding="utf-8")
    chemin.chmod(0o600)
    cfg = config.load(chemin)
    assert cfg.ignorer == [
        {"mot": "TD2", "cours": "XX-PR101-P101", "sauf_si": "TD1"},
        {"mot": "Groupe 2", "cours": "", "sauf_si": ""},
    ]


def test_changer_une_regle_change_l_empreinte_de_la_config(tmp_path):
    chemin = tmp_path / "config.toml"
    empreintes = []
    for regles in ([], [{"mot": "TD2"}], [{"mot": "TD3"}]):
        chemin.write_text(config.dump({**URL, "ignorer": regles}), encoding="utf-8")
        chemin.chmod(0o600)
        empreintes.append(config.load(chemin).digest)
    assert len(set(empreintes)) == 3  # la synchro sait alors qu'il faut tout recomparer, sans alerte


def test_la_synchro_retire_de_l_agenda_les_seances_devenues_ignorees(horaire):
    agenda, etat = FauxAgenda(), {}
    sans_regle = cfg_avec(include=["XX-PR101-P101", "XX-RS102-R102", "XX-LG201-AL1"])
    gardes, _ = courses.split(horaire, sans_regle)
    res = caldav_sync.sync(agenda, ics.prepare(gardes, sans_regle), etat, sans_regle.tz)
    etat.update({"events": res["events"], "count": len(res["events"])})
    assert len(agenda.objets) == 5

    avec_regle = cfg_avec({"mot": "TD2", "cours": "XX-PR101-P101", "sauf_si": "TD1"}, include=["XX-PR101-P101", "XX-RS102-R102", "XX-LG201-AL1"])
    gardes, _ = courses.split(horaire, avec_regle)
    res = caldav_sync.sync(agenda, ics.prepare(gardes, avec_regle), etat, avec_regle.tz)
    assert res["deleted"] == 1 and res["created"] == 0 and len(agenda.objets) == 4
    assert state  # le module d'état est celui qui garde l'empreinte entre deux passages (voir test précédent)
