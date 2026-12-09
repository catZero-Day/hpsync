from icalendar import Calendar

from hpsync import courses, ics

from conftest import faire_cfg, uid


def sortie(events, cfg):
    gardes, _ = courses.split(events, cfg)
    return ics.render(ics.prepare(gardes, cfg), cfg)


def test_aucune_donnee_personnelle_recopiee(avant, cfg):
    # les UID gardent le nom de l'étudiant (c'est la clé de synchro), le reste ne doit rien contenir
    texte = "\n".join(l for l in sortie(avant, cfg).decode().splitlines() if not l.startswith("UID:"))
    for interdit in ("EXEMPLE", "01/01/2000", "Etudiant", "GROUPE", "X-ALT-DESC", "CATEGORIES", "EC-AB1"):
        assert interdit not in texte


def test_uid_conserves(avant, cfg):
    cal = Calendar.from_ical(sortie(avant, cfg))
    uids = {str(e["UID"]) for e in cal.walk("VEVENT")}
    assert uid("Cours-1001-1-Etudiant_Exemple-Index-Education") in uids
    assert not any("Etudiant" in u or "Exemple" in u for u in uids)  # le nom de l'étudiant n'est jamais écrit


def test_feries_transparents_et_en_journee_entiere(avant, cfg):
    cal = Calendar.from_ical(sortie(avant, cfg))
    feries = [e for e in cal.walk("VEVENT") if e["UID"] in {uid(x.uid_hp) for x in avant if x.uid_hp.startswith("Ferie-")}]
    assert len(feries) == 2
    for e in feries:
        assert str(e["TRANSP"]) == "TRANSPARENT"
        assert not hasattr(e["DTSTART"].dt, "hour")
    cours = [e for e in cal.walk("VEVENT") if e["UID"] in {uid(x.uid_hp) for x in avant if x.uid_hp.startswith("Cours-")}]
    assert cours
    assert all(str(e["TRANSP"]) == "OPAQUE" for e in cours)


def test_heures_restent_en_utc(avant, cfg):
    texte = sortie(avant, cfg).decode()
    assert "DTSTART:20261211T081500Z" in texte


def test_couleur_optionnelle(avant):
    assert b"COLOR" not in sortie(avant, faire_cfg())
    assert b"COLOR:#2E86C1" in sortie(avant, faire_cfg(output={"color": "#2E86C1"}))


def test_empreinte_stable_entre_deux_passages(avant, cfg):
    gardes, _ = courses.split(avant, cfg)
    a = {i.uid: i.fp for i in ics.prepare(gardes, cfg)}
    b = {i.uid: i.fp for i in ics.prepare(gardes, cfg)}
    assert a == b
