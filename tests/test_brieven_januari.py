"""Pauze, nieuwe brief met filmpje, om en om versturen, één herinnering, en geen nepadressen (22 dec 2026)."""
import json, os, tempfile
from datetime import datetime, timedelta
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mkdtemp() + "/t.db")
import pytest
from app import models as M
from app.sa import klant as K, outreach_core as oc

FILM, SITE = "https://shopreelsapp.com/site/x.mp4", "https://shopreelsapp.com"
A = "Hi,\n\nYour candles look lovely.\n\nPeople scroll past photos and making videos takes time. ShopReels turns your products into videos.\n\nIs video something for you?\nhttps://shop.example/x\n\nMarcel"
B = f"Hi,\n\nYour candles caught my eye.\n\nI built an app that turns a product photo like that into a short video. Here's one it made for another product:\n{FILM}\n\nWould this work for your shop?\n\nYou can try it free for the first 7 days: https://shop.example/x\n\nMarcel"

@pytest.fixture
def zaak(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", "baas@test.nl")
    M.init_db()
    with M.SessionLocal() as db:
        db.query(M.SALead).delete(); db.query(M.SAProfiel).delete()
        c = db.query(M.Company).filter(M.Company.email == "baas@test.nl").first()
        if not c:
            c = M.Company(name="Baas", email="baas@test.nl", password_hash="x")
            db.add(c)
        db.commit(); cid = c.id
        db.add(M.SAProfiel(company_id=cid, aanbod="a", link="https://shop.example/x", afzender="Marcel", smtp_user="info@test.nl",
                           smtp_pass=K.versleutel("p"), per_dag=10, aan=True)); db.commit()
    monkeypatch.setenv("SA_EIGEN_ECHT", "1"); monkeypatch.setenv("SA_EIGEN_PAUZE_TOT", "2020-01-01"); monkeypatch.setenv("SA_VOORBEELDFILM", FILM)
    monkeypatch.setattr(oc, "bekende_contacten", lambda *a, **k: (set(), set(), None))
    monkeypatch.setattr(oc, "wie_reageerde", lambda *a, **k: (set(), set(), None))
    monkeypatch.setattr(K.det, "verzamel_winkeltekst", lambda w: ("shop", ""))
    return cid

def draai(cid, n=4, start=0):
    uit, logs = [], []
    ai = lambda p: json.dumps({"rapport": "ok", "onderwerp": "your candles", "mail": B if "FILMLINK" in p else A})
    def verstuur(u, w, naam, aan, ond, tekst, *a, **k): uit.append((aan, ond, tekst, k)); return True, "ok"
    zoek = lambda m: [{"website": f"https://s{i}.com", "domein": f"s{i}.com", "email": f"info@s{i}.com", "taal": "EN"} for i in range(start, start + n)]
    K.ronde(cid, zoek=zoek, ai=ai, verstuur=verstuur, log=lambda *a: logs.append(" ".join(map(str, a))))
    return uit, logs

def test_pauze_houdt_alles_tegen(zaak, monkeypatch):
    monkeypatch.setenv("SA_EIGEN_PAUZE_TOT", "2099-01-01")
    uit, logs = draai(zaak); assert uit == [] and "pauze" in logs[0]

def test_zonder_filmpje_geen_brieven(zaak, monkeypatch):
    monkeypatch.delenv("SA_VOORBEELDFILM"); monkeypatch.setattr(K, "VOORBEELDFILM", {"EN": ""})
    uit, logs = draai(zaak); assert uit == [] and "voorbeeldfilmpje" in logs[0]

def test_om_en_om(zaak):
    uit, _ = draai(zaak, 6)
    assert [FILM in t for _, _, t, _ in uit] == [False, True] * 3 and all(k["bericht_id"] for *_, k in uit)

def test_herinnering_een_keer_en_niet_na_reactie(zaak, monkeypatch):
    eerste, _ = draai(zaak, 4)
    assert not [u for u in draai(zaak, 0)[0]]                      # nog geen week
    with M.SessionLocal() as db:
        for x in db.query(M.SALead): x.created_at = datetime.utcnow() - timedelta(days=8)
        db.commit()
    monkeypatch.setattr(oc, "wie_reageerde", lambda *a, **k: ({"anna@s0.com"}, {"info@s1.com"}, None))
    uit, logs = draai(zaak, 0)
    assert [u[0] for u in uit] == ["info@s2.com", "info@s3.com"]
    assert uit[0][1] == "Re: your candles" and uit[0][3]["antwoord_op"] == eerste[2][3]["bericht_id"]
    assert "mailto:info@test.nl" in uit[0][2]
    assert any("brief A: 2 verstuurd, 0 niet aangekomen, 1 reacties" in l for l in logs)
    assert draai(zaak, 0)[0] == []

def test_mailbox_dicht_geen_herinnering(zaak, monkeypatch):
    draai(zaak, 2)
    with M.SessionLocal() as db:
        for x in db.query(M.SALead): x.created_at = datetime.utcnow() - timedelta(days=8)
        db.commit()
    monkeypatch.setattr(oc, "wie_reageerde", lambda *a, **k: (set(), set(), "dicht"))
    assert draai(zaak, 0)[0] == []

def test_nepadressen():
    assert not any(oc.is_bruikbaar_adres(a) for a in ("example@gmail.com", "your@gmail.com", "youremail@shop.com"))
    assert all(oc.is_bruikbaar_adres(a) for a in ("info@shop.com", "katie@shop.com", "janesshop@gmail.com"))

def test_domeincontrole(monkeypatch):
    import dns.resolver as R, dns.exception as X
    def geeft(fout):
        def f(*a, **k): raise fout
        monkeypatch.setattr(R, "resolve", f); return oc.domein_ontvangt_mail("x.com")
    assert geeft(R.NXDOMAIN()) is False and geeft(X.Timeout()) is True
