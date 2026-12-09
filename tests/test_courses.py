from datetime import date

from hpsync import courses

from conftest import faire_cfg


def test_option_non_suivie_est_exclue(avant, cfg):
    gardes, _ = courses.split(avant, cfg)
    sujets = {courses.key(e, cfg) for e in gardes if e.kind == "cours"}
    assert "XX-LG201-AL1" not in sujets and "XX-LG202-NL1" not in sujets
    assert "XX-PR101-P101" in sujets


def test_examen_suit_la_regle_de_sa_matiere(avant):
    cfg = faire_cfg(filter={"exclude": ["XX-SY102-R102X"]})
    gardes, _ = courses.split(avant, cfg)
    codes = {e.subject()[0] for e in gardes if e.kind == "cours"}
    assert "XX-RS102-R102A" not in codes and "XX-SY102-R102X" not in codes


def test_sans_groupe_cours_et_examen_sont_separes(avant):
    cfg = faire_cfg(filter={"exclude": ["XX-RS102-R102A"]}, subjects=[])
    gardes, _ = courses.split(avant, cfg)
    codes = {e.subject()[0] for e in gardes if e.kind == "cours"}
    assert "XX-SY102-R102X" in codes


def test_matiere_nouvelle_incluse_et_signalee(apres):
    cfg = faire_cfg(filter={"include": ["XX-PR101-P101"]})
    gardes, nouvelles = courses.split(apres, cfg)
    assert "XX-GE501-E501" in nouvelles
    assert any(e.subject()[0] == "XX-GE501-E501" for e in gardes)


def test_matiere_classee_nest_plus_signalee(apres):
    cfg = faire_cfg(filter={"include": ["XX-GE501-E501"], "exclude": ["XX-LG201-AL1", "XX-LG202-NL1"]})
    _, nouvelles = courses.split(apres, cfg)
    assert "XX-GE501-E501" not in nouvelles


def test_feries_toujours_gardes(avant):
    cfg = faire_cfg(filter={"exclude": ["XX-PR101-P101"]})
    gardes, _ = courses.split(avant, cfg)
    assert sum(e.kind == "ferie" for e in gardes) == 2


def test_inventaire(avant, cfg):
    lignes = {r["key"]: r for r in courses.inventory(avant, cfg, today=date(2026, 12, 12))}
    assert lignes["XX-LG201-AL1"]["status"] == "exclu"
    assert lignes["XX-PR101-P101"]["count"] == 2
    assert lignes["XX-PR101-P101"]["status"] == "nouveau"
    assert lignes["XX-PR101-P101"]["next"] == date(2026, 12, 15)
    assert lignes["XX-RS102-R102A"]["codes"] == {"XX-RS102-R102A", "XX-SY102-R102X"}


def test_meme_nom_codes_differents_detecte(avant):
    cfg = faire_cfg(subjects=[])
    groupes = courses.same_name(courses.inventory(avant, cfg))
    assert len(groupes) == 1
    assert {r["key"] for r in groupes[0]} == {"XX-RS102-R102A", "XX-SY102-R102X"}
