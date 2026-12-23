"""Proef met nagemaakte cijfers van Post for Me."""
import os, tempfile
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mkdtemp() + "/c.db"); os.environ.setdefault("ADMIN_EMAIL", "baas@x.nl"); os.environ.setdefault("SECRET_KEY", "x")
from datetime import date
import pytest
from app import cijfers as CF, main as M, verbruik  # noqa: F401
from app.models import Base, SessionLocal, engine
W1, W2 = date(2026, 12, 21), date(2026, 12, 28)

def film(i, views, op="2026-12-01T10:00:00Z", **k):
    return {"platform_post_id": i, "caption": f"Film {i}", "platform_url": f"https://instagram.com/reel/{i}", "posted_at": op, "metrics": {"views": views, **k}}

@pytest.fixture
def z(monkeypatch):
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    class Z: films=[]; winkel=None; stuk=False
    monkeypatch.setattr(CF.PL, "accounts", lambda: [{"id": "a", "platform": "instagram", "naam": "slh", "goed": True, "van": "x"}])
    def haal(pad, **q):
        assert pad == "/social-account-feeds/a" and q["expand"] == "metrics"
        if Z.stuk: raise RuntimeError("stuk")
        i = int(q.get("cursor") or 0); return {"data": Z.films[i:i+2], "meta": {"has_more": i + 2 < len(Z.films), "cursor": str(i + 2)}}
    monkeypatch.setattr(CF.PL, "_haal", haal)
    class R:
        status_code = 200
        def json(s): return Z.winkel
    monkeypatch.setattr(CF.requests, "get", lambda *a, **k: R())
    return Z

def rap(w):
    with SessionLocal() as db: return CF.rapport(db, w)

def test_twee_weken(z, monkeypatch):
    monkeypatch.setenv("OFFICE_NUMBERS_KEY", "k")
    z.films = [film("a", 1000, follows=1), film("b", 200), film("c", 1500)]; z.winkel = {"winkels": 3, "betalend": 1, "filmpjes": 10, "geplaatst": 4}
    assert CF.ophalen(W1) == 3 and CF.ophalen(W1) == 3
    r = rap(W1); assert len(r["films"]) == 3 and not r["vergelijk"] and "2.700" in r["zinnen"][0] and "Film c" in r["zinnen"][1]
    z.films = [film("a", 1100, follows=3), film("b", 900), film("c", 1500), film("d", 50, op="2026-12-29T09:00:00Z")]; z.winkel["filmpjes"] = 12
    CF.ophalen(W2); r = rap(W2)
    assert r["erbij"]["weergaven"] == 100 + 700 + 0 + 50 and r["erbij"]["volgers"] == 2 and r["nieuw"] == 1
    assert r["films"][0]["x"].film_id == "b" and r["winkel_erbij"]["filmpjes"] == 2
    assert r["zinnen"][0] == "Je filmpjes zijn deze week 850 keer bekeken."
    with SessionLocal() as db: assert [w["week"] for w in CF.weken(db)] == [W2, W1]

def test_zonder_toestemming_en_storing(z):
    z.films = [{**film("a", 5), "metrics": None}, film("b", None)]
    CF.ophalen(W1); r = rap(W1); assert not r["meetbaar"] and "nog geen weergaven" in r["zinnen"][0]
    z.films = [film("a", 9)]; CF.ophalen(W1); z.films = [film("a", None)]; CF.ophalen(W1)
    assert {f["x"].film_id: f["x"].weergaven for f in rap(W1)["films"]}["a"] == 9      # goede cijfers blijven staan
    z.stuk = True
    with pytest.raises(RuntimeError): CF.ophalen(W1)

def test_alleen_voor_de_baas(z):
    from fastapi.testclient import TestClient
    r = TestClient(M.app).get("/beheer/cijfers", follow_redirects=False); assert r.status_code in (302, 303, 401, 404)

def test_maandag(): assert CF.maandag(date(2026, 12, 27)) == W1 and CF.maandag(W1) == W1
