"""Proef met een nagemaakte Zernio (versie 2): er gaat niets echt online."""
import copy, json, os, tempfile
from datetime import date, datetime, timedelta
os.environ.update(DATABASE_URL="sqlite:///" + tempfile.mkdtemp() + "/t.db", ZERNIO_API_KEY="proef", ADMIN_EMAIL="baas@x.nl", SECRET_KEY="x")
import pytest, requests
from app import plaatser as PL
from app import main as M
from app import verbruik  # noqa: F401  (tabel)
from app.models import Base, Company, SessionLocal, engine

ITEM = {"id": "film-een", "titel": "Film een", "platform": "instagram", "account": "@Sell.Like.A.Human", "film": "https://x.nl/a.mp4",
        "tekst": "Tekst van film een #a #b", "geldig_tot": "2026-12-31", "akkoord": True}
DAG = date(2026, 12, 16)

def ACC(id, naam, platform="instagram", **k):
    return {"id": id, "platform": platform, "username": naam, "profileId": "pr", "status": "connected", "isActive": True, "isEnabled": True,
            "needsReconnection": False, "createdAt": "2026-10-04T10:00:00Z", **k}

def POST(staat, link=None, fout=None):
    return {"id": "p1", "status": "publishing", "platforms": [{"id": "l1", "platform": "instagram", "accountId": "goed", "status": staat,
            "platformPostUrl": link, "error": {"message": fout, "category": None, "source": None} if fout else None}]}

KLAAR = POST("published", "https://instagram.com/reel/1")

class R:
    def __init__(s, code, d): s.status_code, s.d, s.text, s.content = code, d, json.dumps(d), b"x"
    def json(s): return s.d
    def raise_for_status(s): pass

@pytest.fixture
def z(monkeypatch):
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine); PL._laatste_log.clear()
    class Z: plan=[copy.deepcopy(ITEM)]; posts=[]; post=R(202, KLAAR); later=None
    Z.accs=[ACC("fout", "zweersmarcel"), ACC("goed", "sell.like.a.human")]
    Z.profielen=[{"id": "pr", "name": PL.PROFIEL}, {"id": "q", "name": "klant.myshopify.com"}]
    Z.posts=[]; Z.koppel=[]; Z.weg=[]; Z.klus=[]; Z.koppel_antwoord=R(201, {"id": "c1", "status": "awaiting_authorization", "authUrl": "https://instagram.com/oauth"})
    monkeypatch.setattr(PL, "WACHT", 0)
    def blad(lijst, k):     # twee per keer, zoals Zernio bladert
        q = k.get("params") or {}; assert q.get("limit", 50) <= 100
        van = int(q.get("cursor") or 0); hier = [x for x in lijst if "profileId" not in q or x["profileId"] == q["profileId"]]
        meer = van + 2 < len(hier)
        return R(200, {"data": hier[van:van + 2], "pagination": {"nextCursor": str(van + 2) if meer else None, "hasMore": meer}})
    def get(url, **k):
        if url == PL.PLAN_URL: return R(200, {"filmpjes": Z.plan})
        assert url.startswith("https://api.zernio.com/v2/"), url
        if url.endswith("/profiles"): return blad(Z.profielen, k)
        if url.endswith("/accounts"): return blad(Z.accs, k)
        if "/posts/" in url: return R(200, Z.later)
        if "/jobs/" in url: return R(200, Z.klus.pop(0))
        raise AssertionError(url)
    def post(url, **k):
        if url == PL.BASIS + "/connections": Z.koppel.append(k["json"]); return Z.koppel_antwoord
        assert k["headers"]["Idempotency-Key"]      # versie 2 weigert zonder
        if url == PL.BASIS + "/profiles": Z.profielen.append({"id": "nieuw", "name": k["json"]["name"]}); return R(201, Z.profielen[-1])
        assert url == PL.BASIS + "/posts", url
        Z.posts.append(k)
        if isinstance(Z.post, Exception): raise Z.post
        return Z.post
    def delete(url, **k):
        assert k["headers"]["Idempotency-Key"]; Z.weg.append(url)
        return R(202, {"id": "j1", "type": "account_disconnect", "status": "queued", "errors": []})
    monkeypatch.setattr(PL.requests, "get", get); monkeypatch.setattr(PL.requests, "post", post); monkeypatch.setattr(PL.requests, "delete", delete)
    return Z

def stand():
    with SessionLocal() as db: return [(p.plan_id, p.status) for p in db.query(PL.Plaatsing).all()]

def test_goed_account_goede_tekst_en_maar_een_keer(z):
    for _ in range(3): PL.ronde(DAG)
    assert len(z.posts) == 1 and stand() == [("film-een", "geplaatst")]
    j = z.posts[0]["json"]
    assert j["content"] == "Tekst van film een #a #b" and j["mediaItems"][0]["url"] == "https://x.nl/a.mp4"
    assert j["platforms"] == [{"platform": "instagram", "accountId": "goed"}]

@pytest.mark.parametrize("w", [False, "true", 1, None])
def test_zonder_ja_niets(z, w):
    z.plan[0]["akkoord"] = w; PL.ronde(DAG); assert not z.posts

def test_verkeerd_account_niets(z):
    z.accs = z.accs[:1]; PL.ronde(DAG); assert not z.posts and not stand()

@pytest.mark.parametrize("w", [{"needsReconnection": True}, {"status": "disconnected", "isActive": False}, {"status": "parked"}, {"isEnabled": False}])
def test_account_moet_opnieuw_inloggen(z, w):
    z.accs[1].update(w); PL.ronde(DAG); assert not z.posts

def test_verlopen_niets(z):
    PL.ronde(date(2027, 1, 1)); assert not z.posts

@pytest.mark.parametrize("k,v", [("tekst", ""), ("tekst", "#a #b #c #d #e #f"), ("film", ""), ("platform", "x"), ("geldig_tot", "")])
def test_onvolledig_niets(z, k, v):
    z.plan[0][k] = v; PL.ronde(DAG); assert not z.posts

def test_dubbel_id_niets(z):
    z.plan.append(dict(ITEM, film="https://x.nl/b.mp4"))
    with pytest.raises(RuntimeError): PL.ronde(DAG)
    assert not z.posts

@pytest.mark.parametrize("p", [requests.ReadTimeout(), requests.ConnectionError(), R(503, {}), R(409, {})])
def test_onzeker_nooit_opnieuw(z, p):
    z.post = p
    for _ in range(3): PL.ronde(DAG)
    assert len(z.posts) == 1 and stand() == [("film-een", "onzeker")]

def test_mislukt(z):
    z.post = R(400, {"error": {"code": "unknown_field", "message": "nee"}}); PL.ronde(DAG); PL.ronde(DAG)
    assert len(z.posts) == 1 and stand() == [("film-een", "mislukt")]
    with SessionLocal() as db: assert db.query(PL.Plaatsing).one().fout == "Zernio 400: unknown_field: nee"

@pytest.mark.parametrize("onderweg", ["pending", "processing", "uploading"])
def test_later_klaar(z, onderweg):
    z.post = R(202, POST(onderweg)); PL.ronde(DAG); assert stand() == [("film-een", "bezig")]
    z.later = POST(onderweg); PL.ronde(DAG); assert stand() == [("film-een", "bezig")]
    z.later = KLAAR; PL.ronde(DAG); assert stand() == [("film-een", "geplaatst")] and len(z.posts) == 1
    with SessionLocal() as db: assert db.query(PL.Plaatsing).one().link == "https://instagram.com/reel/1"

def test_later_mislukt(z):
    z.post = R(202, POST("pending")); PL.ronde(DAG)
    z.later = POST("failed", fout="te lang"); PL.ronde(DAG); PL.ronde(DAG)
    assert stand() == [("film-een", "mislukt")] and len(z.posts) == 1
    with SessionLocal() as db: assert db.query(PL.Plaatsing).one().fout == "te lang"

def test_herstart_midden_in_versturen(z):
    with SessionLocal() as db:
        db.add(PL.Plaatsing(plan_id="film-een", created_at=datetime.utcnow() - timedelta(hours=1))); db.commit()
    PL.ronde(DAG); assert not z.posts and stand() == [("film-een", "onzeker")]

def test_paginas(z):
    from starlette.testclient import TestClient
    with SessionLocal() as db:
        for m in ("baas@x.nl", "klant@x.nl"): db.add(Company(email=m, name=m, password_hash=M.hash_pw("geheim1234")))
        db.commit()
    def inlog(m):
        c = TestClient(M.app); c.post("/login", data={"email": m, "password": "geheim1234"}); return c
    k = inlog("klant@x.nl")
    assert k.get("/beheer/plaatsen").status_code == 404 and k.post("/beheer/plaatsen/koppel/instagram").status_code == 404
    b = inlog("baas@x.nl"); r = b.get("/beheer/plaatsen")
    assert r.status_code == 200 and "Tekst van film een" in r.text and "@sell.like.a.human" in r.text
    r = b.post("/beheer/plaatsen/koppel/instagram", data={"naam": "x"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "https://instagram.com/oauth"
    assert b.get("/beheer").status_code == 200
    open("/tmp/pag.html", "w").write(b.get("/beheer/plaatsen").text)

SL = "sk_" + "a1" * 32

def test_sleutelveld(z, monkeypatch, capsys):
    from starlette.testclient import TestClient
    monkeypatch.delenv("ZERNIO_API_KEY")
    with SessionLocal() as db:
        for m in ("baas@x.nl", "klant@x.nl"): db.add(Company(email=m, name=m, password_hash=M.hash_pw("geheim1234")))
        db.commit()
    def inlog(m):
        c = TestClient(M.app); c.post("/login", data={"email": m, "password": "geheim1234"}); return c
    assert inlog("klant@x.nl").post("/beheer/plaatsen/sleutel", data={"sleutel": SL}).status_code == 404
    assert not PL.sleutel_aanwezig()
    b = inlog("baas@x.nl")
    assert "Plak hier de sleutel" in b.get("/beheer/plaatsen").text
    assert "geen sleutel van Zernio" in b.post("/beheer/plaatsen/sleutel", data={"sleutel": "hallo"}).text and not PL.sleutel_aanwezig()
    r = b.post("/beheer/plaatsen/sleutel", data={"sleutel": f" {SL}\n"})
    assert "staat erin en werkt" in r.text and "Welk Instagram-account" in r.text and SL not in r.text
    assert PL.sleutel() == SL and PL._kop()["Authorization"] == "Bearer " + SL
    with SessionLocal() as db: assert SL not in db.get(PL.Instelling, "zernio").waarde
    assert SL not in capsys.readouterr().out

def test_afgekeurde_sleutel_niet_bewaard(z, monkeypatch):
    monkeypatch.delenv("ZERNIO_API_KEY")
    monkeypatch.setattr(PL.requests, "get", lambda *a, **k: R(401, {}))
    assert "herkent" in PL.sleutel_bewaren(SL) and not PL.sleutel_aanwezig()

def test_lijst_en_loskoppelen(z, monkeypatch):
    from starlette.testclient import TestClient
    z.accs = [ACC("a1", "rhtnk", "tiktok"), ACC("a2", "klant", profileId="q"), ACC("a3", "derde", profileId="q")]
    weg = z.weg
    with SessionLocal() as db:
        for m in ("baas@x.nl", "klant@x.nl"): db.add(Company(email=m, name=m, password_hash=M.hash_pw("geheim1234")))
        db.commit()
    def inlog(m):
        c = TestClient(M.app); c.post("/login", data={"email": m, "password": "geheim1234"}); return c
    b = inlog("baas@x.nl"); t = b.get("/beheer/plaatsen").text
    assert "klant.myshopify.com" in t and "sinds 2026-10-04" in t and "hangt (3)" in t and "@derde" in t
    assert inlog("klant@x.nl").post("/beheer/plaatsen/los", data={"account": "a1", "naam": "rhtnk"}).status_code == 404
    b.post("/beheer/plaatsen/los", data={"account": "a2", "naam": "rhtnk"}); assert not weg
    z.klus = [{"id": "j1", "status": "running"}, {"id": "j1", "status": "failed", "errors": [{"code": "x", "message": "kan niet"}]}]
    assert "lukte niet" in b.post("/beheer/plaatsen/los", data={"account": "a1", "naam": "rhtnk"}).text
    weg.clear(); z.klus = [{"id": "j1", "status": "running"}, {"id": "j1", "status": "succeeded"}]
    r = b.post("/beheer/plaatsen/los", data={"account": "a1", "naam": "rhtnk"})
    assert weg == [PL.BASIS + "/accounts/a1"] and "@rhtnk is losgekoppeld" in r.text

def test_zelf_kiezen_welk_account(z, monkeypatch):
    from starlette.testclient import TestClient
    gevraagd = z.koppel
    z.accs = z.accs[:1]
    with SessionLocal() as db:
        db.add(Company(email="baas@x.nl", name="b", password_hash=M.hash_pw("geheim1234"))); db.commit()
    b = TestClient(M.app); b.post("/login", data={"email": "baas@x.nl", "password": "geheim1234"})
    assert 'value="sell.like.a.human"' in b.get("/beheer/plaatsen").text
    b.post("/beheer/plaatsen/koppel/instagram", data={"naam": "@Sell.Like.A.Human ", "hoe": "wachtwoord"}, follow_redirects=False)
    assert gevraagd[-1]["forceReauth"] is True and gevraagd[-1]["expectedUsername"] == "sell.like.a.human"
    b.post("/beheer/plaatsen/koppel/instagram", data={"naam": "sell.like.a.human", "hoe": "open"}, follow_redirects=False)
    assert "forceReauth" not in gevraagd[-1] and gevraagd[-1]["expectedUsername"] == "sell.like.a.human"
    n = len(gevraagd); b.post("/beheer/plaatsen/koppel/instagram", data={"naam": " "}, follow_redirects=False)
    assert len(gevraagd) == n
    r = b.get("/beheer/plaatsen?error=account_mismatch&platform=instagram")
    assert "ander account" in r.text and "error=" not in str(r.url)
    assert "@sell.like.a.human is gekoppeld" in b.get("/beheer/plaatsen?connected=instagram&username=sell.like.a.human").text

def test_koppelen_zonder_inlogpagina_en_geweigerd(z):
    assert PL.koppel_link("instagram", "https://k.nl/beheer/plaatsen", "x") == "https://instagram.com/oauth"
    assert z.koppel[-1] == {"platform": "instagram", "profileId": "pr", "redirectUrl": "https://k.nl/beheer/plaatsen", "expectedUsername": "x"}
    z.koppel_antwoord = R(201, {"id": "c1", "status": "connected", "accountIds": ["goed"]})
    assert PL.koppel_link("instagram", "https://k.nl/p", "x") == "https://k.nl/p?connected=instagram"
    z.koppel_antwoord = R(400, {"error": {"code": "invalid_field_value", "message": "nee"}})
    with pytest.raises(RuntimeError, match="invalid_field_value"): PL.koppel_link("instagram", "https://k.nl/p", "x")

def test_eigen_vakje_wordt_gemaakt(z, monkeypatch):
    z.profielen[:] = [{"id": str(i), "name": f"w{i}"} for i in range(5)] + [{"id": "pr", "name": PL.PROFIEL}]
    assert PL.profiel_id() == "pr"                  # staat op de derde bladzijde
    z.profielen.pop(); assert PL.profiel_id() == "nieuw"
    z.profielen.clear()
    monkeypatch.setattr(PL.requests, "post", lambda *a, **k: R(409, {"error": {"code": "x", "details": {"existingProfileId": "al"}}}))
    assert PL.profiel_id() == "al"
