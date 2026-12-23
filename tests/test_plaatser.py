"""Proef met een nagemaakte Post for Me: er gaat niets echt online."""
import copy, json, os, tempfile
from datetime import date, datetime, timedelta
os.environ.update(DATABASE_URL="sqlite:///" + tempfile.mkdtemp() + "/t.db", POSTFORME_API_KEY="proef", ADMIN_EMAIL="baas@x.nl", SECRET_KEY="x")
import pytest, requests
from app import plaatser as PL
from app import main as M
from app import verbruik  # noqa: F401  (tabel)
from app.models import Base, Company, SessionLocal, engine

ITEM = {"id": "film-een", "titel": "Film een", "platform": "instagram", "account": "@Sell.Like.A.Human", "film": "https://x.nl/a.mp4",
        "tekst": "Tekst van film een #a #b", "geldig_tot": "2026-12-31", "akkoord": True}
DAG = date(2026, 12, 16)

def ACC(id, naam, platform="instagram", van=PL.EIGEN, status="connected"):
    return {"id": id, "platform": platform, "username": naam, "external_id": van, "status": status, "access_token": "GEHEIM"}
def UIT(ok, link=None, fout=None): return {"id": "r", "post_id": "p1", "success": ok, "error": fout, "platform_data": {"url": link}}
KLAAR = UIT(True, "https://instagram.com/reel/1")

class R:
    def __init__(s, code, d): s.status_code, s.d, s.text, s.content = code, d, json.dumps(d), b"x"
    def json(s): return s.d
    def raise_for_status(s): pass

@pytest.fixture
def z(monkeypatch):
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine); PL._laatste_log.clear()
    class Z: plan=[copy.deepcopy(ITEM)]; post=R(201, {"id": "p1", "status": "processing"})
    Z.accs=[ACC(f"w{i}", "sell.like.a.human", van="klant.myshopify.com") for i in range(60)] + [ACC("fout", "zweersmarcel"), ACC("goed", "sell.like.a.human")]
    Z.posts=[]; Z.koppel=[]; Z.weg=[]; Z.uitslag=[]; Z.kwijt=False
    def get(url, **k):
        if url == PL.PLAN_URL: return R(200, {"filmpjes": Z.plan})
        assert url.startswith("https://api.postforme.dev/v1/"), url
        q = k.get("params") or {}; pad = url[len(PL.BASIS):]
        if pad == "/social-accounts":       # het filter doet hier met opzet niets
            v = q.get("offset", 0); return R(200, {"data": Z.accs[v:v + q["limit"]]})
        if pad.startswith("/social-accounts/"):
            a = [x for x in Z.accs if x["id"] == pad.split("/")[2]]; return R(200, a[0]) if a else R(404, {"message": "weg"})
        if pad == "/social-post-results": return R(404, {}) if Z.kwijt else R(200, {"data": Z.uitslag})
        raise AssertionError(url)
    def post(url, **k):
        if url.endswith("/auth-url"): Z.koppel.append(k["json"]); return R(200, {"url": "https://instagram.com/oauth"})
        if url.endswith("/disconnect"): Z.weg.append(url.split("/")[-2]); return R(200, {})
        assert url == PL.BASIS + "/social-posts", url
        Z.posts.append(k)
        if isinstance(Z.post, Exception): raise Z.post
        return Z.post
    monkeypatch.setattr(PL.requests, "get", get); monkeypatch.setattr(PL.requests, "post", post)
    return Z

def stand():
    with SessionLocal() as db: return [(p.plan_id, p.status) for p in db.query(PL.Plaatsing).all()]
def rij():
    with SessionLocal() as db: return db.query(PL.Plaatsing).one()

def test_goed_account_goede_tekst_en_maar_een_keer(z):
    PL.ronde(DAG); assert stand() == [("film-een", "bezig")]
    PL.ronde(DAG); assert stand() == [("film-een", "bezig")]
    z.uitslag = [KLAAR]
    for _ in range(3): PL.ronde(DAG)
    assert len(z.posts) == 1 and stand() == [("film-een", "geplaatst")] and rij().link == "https://instagram.com/reel/1"
    j = z.posts[0]["json"]
    assert j["caption"] == "Tekst van film een #a #b" and j["media"] == [{"url": "https://x.nl/a.mp4"}] and j["social_accounts"] == ["goed"]

@pytest.mark.parametrize("w", [False, "true", 1, None])
def test_zonder_ja_niets(z, w):
    z.plan[0]["akkoord"] = w; PL.ronde(DAG); assert not z.posts

def test_account_van_een_winkel_telt_niet(z):
    z.accs = z.accs[:-1]; PL.ronde(DAG); assert not z.posts and not stand()

def test_account_moet_opnieuw_inloggen(z):
    z.accs[-1]["status"] = "disconnected"; PL.ronde(DAG); assert not z.posts

def test_verlopen_niets(z):
    PL.ronde(date(2027, 1, 1)); assert not z.posts

@pytest.mark.parametrize("k,v", [("tekst", ""), ("tekst", "#a #b #c #d #e #f"), ("film", ""), ("platform", "x"), ("geldig_tot", "")])
def test_onvolledig_niets(z, k, v):
    z.plan[0][k] = v; PL.ronde(DAG); assert not z.posts

def test_dubbel_id_niets(z):
    z.plan.append(dict(ITEM, film="https://x.nl/b.mp4"))
    with pytest.raises(RuntimeError): PL.ronde(DAG)
    assert not z.posts

@pytest.mark.parametrize("p", [requests.ReadTimeout(), requests.ConnectionError(), R(503, {}), R(409, {}), R(201, {})])
def test_onzeker_nooit_opnieuw(z, p):
    z.post = p
    for _ in range(3): PL.ronde(DAG)
    assert len(z.posts) == 1 and stand() == [("film-een", "onzeker")]

def test_mislukt(z):
    z.post = R(400, {"message": "nee"}); PL.ronde(DAG); PL.ronde(DAG)
    assert len(z.posts) == 1 and stand() == [("film-een", "mislukt")] and rij().fout == "Post for Me 400: nee"

@pytest.mark.parametrize("f,t", [("te lang", "te lang"), ({"message": "mag niet"}, "mag niet")])
def test_later_mislukt(z, f, t):
    PL.ronde(DAG); z.uitslag = [UIT(False, fout=f)]; PL.ronde(DAG); PL.ronde(DAG)
    assert stand() == [("film-een", "mislukt")] and len(z.posts) == 1 and rij().fout == t

def test_oud_bericht_van_zernio_houdt_niets_tegen(z):
    with SessionLocal() as db: db.add(PL.Plaatsing(plan_id="oud", post_id="zernio1")); db.commit()
    z.kwijt = True; PL.ronde(DAG); assert stand() == [("oud", "onzeker"), ("film-een", "bezig")]

def test_herstart_midden_in_versturen(z):
    with SessionLocal() as db:
        db.add(PL.Plaatsing(plan_id="film-een", created_at=datetime.utcnow() - timedelta(hours=1))); db.commit()
    PL.ronde(DAG); assert not z.posts and stand() == [("film-een", "onzeker")]

def inlog(m):
    from starlette.testclient import TestClient
    with SessionLocal() as db:
        if not db.query(Company).filter(Company.email == m).first(): db.add(Company(email=m, name=m, password_hash=M.hash_pw("geheim1234"))); db.commit()
    c = TestClient(M.app); c.post("/login", data={"email": m, "password": "geheim1234"}); return c

def test_paginas_en_koppelen(z):
    k, b = inlog("klant@x.nl"), inlog("baas@x.nl")
    assert k.get("/beheer/plaatsen").status_code == 404 and k.post("/beheer/plaatsen/koppel/instagram", data={"naam": "x"}).status_code == 404
    t = b.get("/beheer/plaatsen").text
    assert "Tekst van film een" in t and "@sell.like.a.human" in t and "GEHEIM" not in t and "ernio" not in t
    r = b.post("/beheer/plaatsen/koppel/instagram", data={"naam": "@Sell.Like.A.Human "}, follow_redirects=False)
    assert r.status_code == 200 and 'location.replace("https://instagram.com/oauth")' in r.text and "<a" not in r.text
    assert z.koppel == [{"platform": "instagram", "external_id": PL.EIGEN, "permissions": ["posts", "feeds"], "platform_data": {"instagram": {"connection_type": "instagram"}}}]
    b.post("/beheer/plaatsen/koppel/instagram", data={"naam": " "}, follow_redirects=False); assert len(z.koppel) == 1
    r = b.get("/beheer/plaatsen?isSuccess=true&accountIds=goed"); assert "@sell.like.a.human is gekoppeld" in r.text and "isSuccess" not in str(r.url) and not z.weg
    assert "ander Instagram-account open: @zweersmarcel" in b.get("/beheer/plaatsen?isSuccess=true&accountIds=fout").text and z.weg == ["fout"]
    assert "niet gelukt" in b.get("/beheer/plaatsen?isSuccess=true&accountIds=w1").text and z.weg == ["fout"]     # van een winkel: nooit aanraken
    assert "geen toestemming" in b.get("/beheer/plaatsen?isSuccess=false&accountIds=&error=access_denied").text
    open("/tmp/pag.html", "w").write(b.get("/beheer/plaatsen").text)

SL = "pfm_" + "a1" * 24
def test_sleutelveld(z, monkeypatch, capsys):
    monkeypatch.delenv("POSTFORME_API_KEY"); k, b = inlog("klant@x.nl"), inlog("baas@x.nl")
    assert k.post("/beheer/plaatsen/sleutel", data={"sleutel": SL}).status_code == 404 and not PL.sleutel_aanwezig()
    assert "Plak hier de sleutel van Post for Me" in b.get("/beheer/plaatsen").text
    assert "geen sleutel" in b.post("/beheer/plaatsen/sleutel", data={"sleutel": "hallo"}).text and not PL.sleutel_aanwezig()
    r = b.post("/beheer/plaatsen/sleutel", data={"sleutel": f" {SL}\n"})
    assert "staat erin en werkt" in r.text and "Welk Instagram-account" in r.text and SL not in r.text and PL.sleutel() == SL
    with SessionLocal() as db: assert SL not in db.get(PL.Instelling, "postforme").waarde
    assert SL not in capsys.readouterr().out

def test_afgekeurde_sleutel_niet_bewaard(z, monkeypatch):
    monkeypatch.delenv("POSTFORME_API_KEY"); monkeypatch.setattr(PL.requests, "get", lambda *a, **k: R(401, {}))
    assert "herkent" in PL.sleutel_bewaren(SL) and not PL.sleutel_aanwezig()

def test_terug_naar_het_adres_waar_je_inlogde(z):
    b = inlog("baas@x.nl"); A, B = "office.nocturoapps.com", "nocturo-offerte.onrender.com"; q = "/beheer/plaatsen?isSuccess=true&accountIds=goed"
    PL.koppel_link("instagram", "sell.like.a.human", "https://" + A)
    r = b.get(q, headers={"host": B}, follow_redirects=False); assert r.headers["location"] == "https://" + A + q
    r = b.get(q, headers={"host": A}, follow_redirects=False); assert r.headers["location"] == "/beheer/plaatsen"
    PL.koppel_link("instagram", "x", "https://kwaad.nl"); assert PL.terug_adres("https://" + B) == ""

@pytest.mark.parametrize("in_, uit", [("https://www.instagram.com/oauth/authorize?client_id=1&x=a%2Fb", "https://www.instagram.com/oauth/authorize/?client_id=1&x=a%2Fb#weblink"),
    ("https://www.instagram.com/oauth/authorize/?a=1", "https://www.instagram.com/oauth/authorize/?a=1#weblink"), ("https://www.tiktok.com/v2/auth/authorize?a=1", "https://www.tiktok.com/v2/auth/authorize?a=1")])
def test_instagram_blijft_in_de_browser(z, monkeypatch, in_, uit):
    monkeypatch.setattr(PL.requests, "post", lambda *a, **k: R(200, {"url": in_}))
    assert PL.koppel_link("instagram", "x") == uit
