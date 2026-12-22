"""Extra stijlen, eigen tekst, eindscherm en filmplan; de montagemachine is nagemaakt."""
import json, os, tempfile
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mkdtemp() + "/t.db")
os.environ.setdefault("ADMIN_EMAIL", "baas@x.nl"); os.environ.setdefault("SECRET_KEY", "x")
import pytest
from fastapi.testclient import TestClient
from app import filmplan as FP, main as M, video as VA
from app.models import Base, Company, SessionLocal, Video, engine

class R:
    status_code, text = 200, ""
    def json(s): return {}

@pytest.fixture
def m(monkeypatch):
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    for k, w in {"MONTAGE_AAN": "1", "RENDER_MONTAGE_API_KEY": "k", "MONTAGE_SECRET": "s"}.items(): monkeypatch.setenv(k, w)
    jobs = []
    monkeypatch.setattr(VA.requests, "post", lambda url, **k: (jobs.append(k["json"]["input"][0]), R())[1])
    monkeypatch.setattr(VA, "clip_verwerken", lambda pad, vol: (b"film", 8.0, None))
    monkeypatch.setattr(VA, "schrijf_voiceover", lambda *a, **k: ("Tekst van het kantoor.", "product"))
    monkeypatch.setattr(VA, "start_op_achtergrond", lambda i, *a: VA._start(i, *a))
    monkeypatch.setattr(VA, "is_proef", lambda c: False)
    with SessionLocal() as db:
        db.add(Company(name="Baas", email=os.environ["ADMIN_EMAIL"], password_hash="x")); db.commit()
    return jobs

ITEM = {"id": "ijs", "titel": "Hook", "stijl": "tip", "taal": "en", "clip": FP.BRON + "ads/a.mp4", "winkel": "Sell like a Human",
        "tekst": "My own words.", "slotzin": "Link in bio.", "regels": ["Nocturo"], "knop": "Link in bio"}

def test_filmplan(m, monkeypatch):
    plan = [dict(ITEM), {**ITEM, "id": "vreemd", "clip": "https://elders.nl/a.mp4"}, {**ITEM, "id": "oud", "stijl": "luxe"}]
    monkeypatch.setattr(FP, "lees_plan", lambda: plan)
    def clip(u):
        os.makedirs(VA.CLIP_MAP, exist_ok=True); p = VA.CLIP_MAP + "/t.mp4"; open(p, "wb").write(b"x"); return p
    monkeypatch.setattr(FP, "_haal_clip", clip)
    FP.ronde(os.environ["ADMIN_EMAIL"], "https://k.nl"); FP.ronde(os.environ["ADMIN_EMAIL"], "https://k.nl")
    assert len(m) == 2                                    # één keer per id, vreemde clip niet
    j, oud = m
    assert j["style"] == "tip" and j["hook"] == "Hook" and j["voice"]["text"] == "My own words." and j["voice"]["endText"] == "Link in bio."
    assert j["end"] == {"logo": "sell-like-a-human", "name": "Sell like a Human", "lines": ["Nocturo"], "button": "Link in bio"}
    assert oud["voice"]["text"] == "My own words. Link in bio." and "end" not in oud and "endText" not in oud["voice"]

def test_gewoon_filmpje_blijft_gelijk(m):
    with SessionLocal() as db:
        c = db.query(Company).first()
        v = Video(company_id=c.id, title="T", lang="nl", stijl="foto", clip="/tmp/nietbestaand", winkel="W", site="w.nl"); db.add(v); db.commit(); i = v.id
    VA._start(i, "https://k.nl", "W", "w.nl")
    j = m[0]
    assert j["voice"]["text"] == "Tekst van het kantoor." and set(j) == {"jobId", "callbackUrl", "style", "title", "price", "website", "cta", "media", "voice", "music", "musicVolume"}
    assert set(j["voice"]) == {"text", "voiceId", "model"}

def test_pagina(m, monkeypatch):
    with SessionLocal() as db: c = db.query(Company).first(); db.expunge(c)
    monkeypatch.setattr(M, "company_ctx", lambda r, db: (c, "nl"))
    t = TestClient(M.app).get("/video").text
    assert "Verkooptip" in t and 'name="eigen_tekst"' in t and 'value="plakker"' in t and 'value="foto"' in t
