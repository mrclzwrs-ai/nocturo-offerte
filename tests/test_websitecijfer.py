"""Proef van het gratis websitecijfer met een nagemaakte Claude en een nagemaakte website."""
import os, tempfile
os.environ.update(DATABASE_URL="sqlite:///" + tempfile.mkdtemp() + "/t.db", ADMIN_EMAIL="baas@x.nl", SECRET_KEY="x")
import hashlib
import pytest
from fastapi.testclient import TestClient
from app import check as WC, main as M, websitecijfer as WG
from app.i18n import LANGS
from app.models import Base, SessionLocal, WebsiteCijfer, engine
from app.websitecijfer_teksten import TEKST, _K

ANTW = {"cijfers": dict(binnenkomen=4, wakker=5, nut=7, twijfel=4, stap=7, contact=6, vindbaar=6), "oordeel": "Mooi, <b>maar</b>.",
        "punten": [{"titel": f"Punt {i}", "uitleg": "Uitleg"} for i in range(3)], "goed": "De prijs staat erbij."}
SITE = {"start": "https://winkel.nl", "paginas": [{"url": "u", "titel": "", "beschrijving": "", "tekst": "x" * 400}], "fotos": [], "socials": {}}


@pytest.fixture
def z(monkeypatch):
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine); WG._bezoekers.clear()
    monkeypatch.delenv("WEBSITECIJFER_AAN", raising=False)
    monkeypatch.setattr(WG, "PROEF_HASH", hashlib.sha256(b"geheim").hexdigest())
    monkeypatch.setattr(WG, "_start", WG._doe)
    monkeypatch.setattr(WC, "lees_website", lambda u: SITE)
    n = []
    monkeypatch.setattr("app.ai._call_tool", lambda *a, **k: n.append(1) or ANTW)
    c = TestClient(M.app); c.n = n
    return c


def test_dicht_zonder_proeflink(z):
    assert z.get("/websitecijfer").status_code == 404
    assert z.post("/websitecijfer", data={"url": "winkel.nl"}).status_code == 404
    assert z.get("/websitecijfer?proef=fout").status_code == 404


def test_hele_weg_en_bewaren(z):
    assert z.get("/websitecijfer?proef=geheim&taal=nl").status_code == 200
    r = z.post("/websitecijfer", data={"url": "winkel.nl"})
    assert "5,6" in r.text and "Punt 2" in r.text and "&lt;b&gt;" in r.text and "/aanmelden" in r.text
    assert z.post("/websitecijfer", data={"url": "winkel.nl"}).url == r.url and len(z.n) == 1


def test_open_en_alle_talen(z, monkeypatch):
    monkeypatch.setenv("WEBSITECIJFER_AAN", "1")
    for l in LANGS:
        assert set(TEKST[l]) == set(_K) and all(TEKST[l].values())
        assert z.get("/websitecijfer?taal=" + l).status_code == 200


def test_grenzen(z, monkeypatch):
    monkeypatch.setenv("WEBSITECIJFER_AAN", "1"); monkeypatch.setattr(WG, "PER_DAG", 2)
    codes = [z.post("/websitecijfer", data={"url": f"w{i}.nl"}).status_code for i in range(3)]
    assert codes == [200, 200, 429] and len(z.n) == 2
    monkeypatch.setattr(WG, "PER_DAG", 99)
    for i in range(9): z.post("/websitecijfer", data={"url": f"v{i}.nl"})
    assert len(z.n) == WG.PER_BEZOEKER


@pytest.mark.parametrize("u", ["", "hallo", "ftp://x.nl", "http://a@x.nl", "x.nl:22", "a b.nl"])
def test_geen_webadres(z, monkeypatch, u):
    monkeypatch.setenv("WEBSITECIJFER_AAN", "1")
    assert z.post("/websitecijfer", data={"url": u}).status_code == 400 and not z.n


def test_te_weinig_tekst_geen_cijfer(z, monkeypatch):
    monkeypatch.setenv("WEBSITECIJFER_AAN", "1")
    monkeypatch.setattr(WC, "lees_website", lambda u: {**SITE, "paginas": [{"tekst": "leeg"}]})
    z.get("/websitecijfer?taal=nl")
    assert TEKST["nl"]["fout_lezen"] in z.post("/websitecijfer", data={"url": "w.nl"}).text and not z.n


def test_geen_interne_adressen(monkeypatch):
    for u in ("http://127.0.0.1", "http://169.254.169.254/x", "http://10.0.0.1", "http://100.64.0.1", "http://[::1]"):
        assert not WC._veilig(u)

    class R:
        is_redirect, headers = True, {"location": "http://127.0.0.1/geheim"}
        def __enter__(s): return s
        def __exit__(s, *a): pass
    gehaald = []
    monkeypatch.setattr(WC.requests, "get", lambda u, **k: gehaald.append(u) or R())
    assert WC._haal("http://1.1.1.1")[0] is None and gehaald == ["http://1.1.1.1"]


def test_google_gegevens(monkeypatch):
    html = '<title>Kaarsen</title><meta name="robots" content="noindex,follow"><h1>Mooie <b>kaarsen</b></h1><p>tekst</p>'
    monkeypatch.setattr(WC, "_haal", lambda u: (html, "https://w.nl/"))
    s = WC.lees_website("w.nl")
    assert s["vindbaar"] == {"hoofdkoppen": ["Mooie kaarsen"], "noindex": True}


def test_oude_uitslag_blijft_te_openen(z, monkeypatch):
    import json
    monkeypatch.setenv("WEBSITECIJFER_AAN", "1")
    oud = WG.schoon(ANTW); oud["cijfers"].pop("vindbaar")
    with SessionLocal() as db:
        db.add(WebsiteCijfer(token="oud", url="https://w.nl", host="w.nl", lang="nl", status="klaar", result_json=json.dumps(oud))); db.commit()
    assert z.get("/websitecijfer/oud").status_code == 200
    z.get("/websitecijfer?taal=nl"); z.post("/websitecijfer", data={"url": "w.nl"})
    assert len(z.n) == 1
