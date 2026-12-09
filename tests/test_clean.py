from hpsync import clean
from hpsync.parse import Event, parse_description


def trouver(events, fragment):
    return next(e for e in events if fragment in e.uid_hp)


def test_titre_cours_avec_memo(avant, cfg):
    assert clean.title(trouver(avant, "-1-"), cfg) == "Programmation · Théorie"


def test_titre_sans_renommage_garde_le_nom_hyperplanning(avant, cfg):
    assert clean.title(trouver(avant, "-6-"), cfg) == "Séminaire · CTF"


def test_titre_asynchrone(avant, cfg):
    assert clean.title(trouver(avant, "-5-"), cfg) == "Programmation · Capsule vidéo (asynchrone)"


def test_titre_examens(avant, cfg):
    assert clean.title(trouver(avant, "-7-"), cfg) == "EXAMEN écrit · Réseaux avancés"
    assert clean.title(trouver(avant, "-8-"), cfg) == "EXAMEN oral · Projet"


def test_memo_identique_au_nom_est_ignore(cfg):
    ev = Event("x-Index-Education", None, None, "", "", parse_description("Matière : XX-AA1-B1 - Anglais\nMémo : anglais\nType : Cours"))
    assert clean.title(ev, cfg) == "Anglais"


def mkroom(texte):
    ev = Event("u", None, None, "", "", {"salle": texte})
    return clean.location(ev)


def test_local_simple():
    assert mkroom("IE-A.1.01 (IE-L.115) - 36 pl.") == "A.1.01"


def test_plusieurs_locaux():
    assert mkroom("IE-B.2.03 - 24 pl., IE-A.1.01 (IE-L.115) - 36 pl.") == "B.2.03, A.1.01"


def test_local_inconnu_garde_tel_quel_sans_capacite():
    assert mkroom("Auditoire principal - 120 pl.") == "Auditoire principal"
    assert mkroom("Salle (annexe) 3") == "Salle (annexe) 3"


def test_locaux_en_double_dedoublonnes():
    assert mkroom("IE-A.1.01 - 36 pl., IE-A.1.01 - 36 pl.") == "A.1.01"


def test_local_vient_de_location_si_pas_de_champ():
    ev = Event("u", None, None, "", "IE-C.0.10 - 20 pl.", {})
    assert clean.location(ev) == "C.0.10"


def test_description_profs_en_casse_normale(avant, cfg):
    assert clean.description(trouver(avant, "-2-")) == "Martin Claire, Durand Paul-Henri"
    assert clean.description(trouver(avant, "-4-")) == "De Vries Pieter"


def test_description_sans_promotions_ni_html(avant):
    for ev in avant:
        d = clean.description(ev)
        assert "EC-" not in d and "GROUPE" not in d and "<" not in d
