import pytest

from hpsync import caldav_sync, courses, ics
from hpsync.errors import HpError
from hpsync.parse import parse_feed

from conftest import uid


def preparer(events, cfg):
    gardes, _ = courses.split(events, cfg)
    return ics.prepare(gardes, cfg)


def passer(agenda, events, cfg, etat, **kw):
    res = caldav_sync.sync(agenda, preparer(events, cfg), etat, cfg.tz, **kw)
    etat.update({"events": res["events"], "count": len(res["events"])})
    return res


def test_premier_passage_cree_tout(avant, cfg, agenda):
    res = passer(agenda, avant, cfg, {})
    assert res["created"] == len(preparer(avant, cfg)) == len(agenda.objets)
    assert res["updated"] == res["deleted"] == 0


def test_second_passage_ne_fait_rien(avant, cfg, agenda):
    etat = {}
    passer(agenda, avant, cfg, etat)
    agenda.ecritures = 0
    res = passer(agenda, avant, cfg, etat)
    assert (res["created"], res["updated"], res["deleted"]) == (0, 0, 0)
    assert agenda.ecritures == 0


def test_ajout_modification_suppression(avant, apres, cfg, agenda):
    etat = {}
    passer(agenda, avant, cfg, etat)
    res = passer(agenda, apres, cfg, etat)
    assert (res["created"], res["updated"], res["deleted"]) == (1, 1, 1)
    assert uid("Cours-1005-5-Etudiant_Exemple-Index-Education") not in agenda.objets
    assert uid("Cours-1009-9-Etudiant_Exemple-Index-Education") in agenda.objets
    assert "DTSTART:20261211T091500Z" in agenda.objets[uid("Cours-1001-1-Etudiant_Exemple-Index-Education")].data.replace("\r", "")


def test_evenement_hors_ecole_jamais_supprime(avant, cfg, agenda):
    agenda.ajouter_perso("perso-123")
    agenda.ajouter_perso("autre-Index-Education-pas-a-la-fin")
    passer(agenda, avant, cfg, {})
    assert "perso-123" in agenda.objets
    assert "autre-Index-Education-pas-a-la-fin" in agenda.objets


def test_evenement_ecole_disparu_du_flux_est_supprime(avant, cfg, agenda):
    agenda.ajouter_perso("Cours-9999-1-Quelqu_un-Index-Education")
    res = passer(agenda, avant, cfg, {})
    assert res["deleted"] == 1
    assert "Cours-9999-1-Quelqu_un-Index-Education" not in agenda.objets


def test_evenement_efface_cote_serveur_est_recree(avant, cfg, agenda):
    etat = {}
    passer(agenda, avant, cfg, etat)
    del agenda.objets[uid("Cours-1001-1-Etudiant_Exemple-Index-Education")]
    res = passer(agenda, avant, cfg, etat)
    assert res["created"] == 1


def test_dry_run_necrit_rien(avant, apres, cfg, agenda):
    etat = {}
    passer(agenda, avant, cfg, etat)
    photo = {u: o.data for u, o in agenda.objets.items()}
    res = caldav_sync.sync(agenda, preparer(apres, cfg), etat, cfg.tz, dry_run=True)
    assert (res["created"], res["updated"], res["deleted"]) == (1, 1, 1)
    assert {u: o.data for u, o in agenda.objets.items()} == photo


def test_flux_vide_ou_invalide_ne_supprime_rien(avant, cfg, agenda):
    passer(agenda, avant, cfg, {})
    avant_n = len(agenda.objets)
    with pytest.raises(HpError):
        parse_feed(b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n")
    with pytest.raises(HpError):
        parse_feed(b"<html>connexion</html>")
    with pytest.raises(HpError):
        caldav_sync.sync(agenda, [], {"count": avant_n}, cfg.tz)
    assert len(agenda.objets) == avant_n


def test_chute_brutale_bloquee_sauf_force(avant, cfg, agenda):
    etat = {}
    passer(agenda, avant, cfg, etat)
    n = len(agenda.objets)
    peu = [e for e in avant if "-1-" in e.uid_hp or "-2-" in e.uid_hp]
    items = preparer(peu, cfg)
    with pytest.raises(HpError, match="force"):
        caldav_sync.sync(agenda, items, etat, cfg.tz)
    assert len(agenda.objets) == n
    res = caldav_sync.sync(agenda, items, etat, cfg.tz, force=True)
    assert res["deleted"] == n - len(items)


def test_coupure_reseau_en_ecriture_donne_une_erreur_claire_puis_reprend(avant, cfg, agenda, monkeypatch):
    envoi = agenda.save_event
    appels = []

    def coupe(data):
        appels.append(1)
        if len(appels) == 3:
            raise ConnectionError("réseau coupé")
        envoi(data)

    monkeypatch.setattr(agenda, "save_event", coupe)
    etat = {}
    with pytest.raises(HpError, match="interrompue"):
        passer(agenda, avant, cfg, etat)
    assert etat == {} and 0 < len(agenda.objets) < len(preparer(avant, cfg))
    monkeypatch.setattr(agenda, "save_event", envoi)  # le réseau revient : le passage suivant complète sans doublon
    passer(agenda, avant, cfg, etat)
    assert len(agenda.objets) == len(preparer(avant, cfg))


def test_lecture_impossible_de_l_agenda_donne_une_erreur_claire(avant, cfg, agenda, monkeypatch):
    def casse():
        raise TimeoutError()

    monkeypatch.setattr(agenda, "events", casse)
    with pytest.raises(HpError, match="lecture de l'agenda impossible"):
        passer(agenda, avant, cfg, {})
