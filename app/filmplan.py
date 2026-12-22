"""Het filmplan: het kantoor maakt Marcels eigen filmpjes, aangestuurd via Claude (22 dec 2026).

Claude zet een film (clip + tekst + stijl) in filmplan.json op GitHub, op dezelfde aparte branch als het
plaatsplan. Het kantoor leest dat elke paar minuten en maakt de film op het account van de beheerder,
met de eigen montagemachine. Er gaat hier NIETS online: plaatsen loopt apart, via plaatser.py, na Marcels ja.

Vangnetten: elk id wordt één keer gemaakt (unieke plan_id), clips alleen van onze eigen website,
en hoogstens MAX_PER_DAG films per dag, zodat een foutje in het plan nooit veel stemkosten geeft.
Alle regels in het logboek beginnen met [FILMPLAN]."""
import os
import threading
import time
import uuid
from datetime import datetime, timedelta

import requests
from sqlalchemy.exc import IntegrityError

from . import video as VA
from .models import Company, SessionLocal, Video

PLAN_URL = os.environ.get("FILMPLAN_URL", "https://raw.githubusercontent.com/mrclzwrs-ai/nocturo-offerte/plaatsplan/filmplan.json")
BRON = "https://shopreelsapp.com/site/"     # alleen clips van onze eigen website
MAX_PER_DAG = 10
MAX_CLIP = 60 * 1024 * 1024
ELKE = 120
_gemeld: dict = {}


def log(tekst: str):
    print(f"[FILMPLAN] {tekst}", flush=True)


def _log_eens(sleutel: str, tekst: str):
    if _gemeld.get(sleutel) != tekst:
        _gemeld[sleutel] = tekst
        log(tekst)


def lees_plan() -> list:
    r = requests.get(PLAN_URL, timeout=20, headers={"Cache-Control": "no-cache"})
    if r.status_code == 404:
        return []
    r.raise_for_status()
    films = r.json().get("films")
    if not isinstance(films, list):
        raise RuntimeError("filmplan.json heeft geen lijst met films")
    return films


def fout_in(it) -> str:
    if not isinstance(it, dict) or not str(it.get("id") or "").strip():
        return "id ontbreekt"
    if not str(it.get("clip") or "").startswith(BRON) or ".." in it["clip"]:
        return "clip staat niet op onze eigen website"
    if not str(it.get("tekst") or "").strip():
        return "tekst ontbreekt"
    if it.get("stijl") not in VA.stijlen():
        return f"onbekende stijl {it.get('stijl')}"
    if it.get("taal") not in VA.VOICE_IDS:
        return "onbekende taal"
    return ""


def _haal_clip(url: str) -> str:
    os.makedirs(VA.CLIP_MAP, exist_ok=True)
    pad = os.path.join(VA.CLIP_MAP, f"plan-{uuid.uuid4().hex}.mp4")
    grootte = 0
    try:
        with requests.get(url, timeout=60, stream=True, allow_redirects=False) as r:
            if r.status_code != 200:
                raise RuntimeError(f"clip ophalen gaf {r.status_code}")
            with open(pad, "wb") as uit:
                for stuk in r.iter_content(256 * 1024):
                    grootte += len(stuk)
                    if grootte > MAX_CLIP:
                        raise RuntimeError("clip is te groot")
                    uit.write(stuk)
    except Exception:
        if os.path.exists(pad):
            os.remove(pad)
        raise
    return pad


def ronde(admin_email: str, basis: str):
    films = lees_plan()
    if not films:
        return
    with SessionLocal() as db:
        c = db.query(Company).filter(Company.email == admin_email).first() if admin_email else None
        if not c:
            _log_eens("beheerder", "beheerder niet gevonden, niets gemaakt")
            return
        for it in films:
            fout = fout_in(it)
            if fout:
                _log_eens(f"fout-{it.get('id') if isinstance(it, dict) else it}", f"overgeslagen: {fout}")
                continue
            pid = str(it["id"]).strip()[:120]
            v = db.query(Video).filter(Video.plan_id == pid).first()
            if v:
                if v.status in ("completed", "failed"):
                    _log_eens(pid, f"{pid}: {v.status} {v.url if v.status == 'completed' else v.error}")
                continue
            vandaag = datetime.utcnow() - timedelta(hours=24)
            if db.query(Video).filter(Video.plan_id != "", Video.created_at >= vandaag).count() >= MAX_PER_DAG:
                _log_eens("max", f"al {MAX_PER_DAG} films in 24 uur, de rest wacht")
                return
            # eerst de rij (houdt het id bezet), dan pas werk doen
            v = Video(company_id=c.id, plan_id=pid, title=str(it.get("titel") or pid)[:255], lang=it["taal"], stijl=it["stijl"],
                      muziek=it.get("muziek") if it.get("muziek") in VA.MUZIEK_KEYS else "",
                      stem=it.get("stem") if it.get("stem") in VA.STEMMEN else "",
                      winkel=str(it.get("winkel") or c.name)[:255], site=str(it.get("site") or "")[:255],
                      eigen_tekst=str(it["tekst"]).strip()[:VA.EIGEN_TEKST_MAX],
                      slot=VA.slot_json(it.get("slotzin") or "", it.get("regels"), it.get("knop") or ""))
            db.add(v)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                continue
            try:
                v.clip = _haal_clip(it["clip"])
                db.commit()
            except Exception as ex:
                v.status, v.error = "failed", f"Clip: {ex}"[:500]
                db.commit()
                continue
            VA.start_op_achtergrond(v.id, basis, v.winkel, v.site)
            log(f"{pid}: gestart als video {v.id} ({v.stijl})")


def start():
    admin = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    basis = os.environ.get("BASE_URL", "").rstrip("/")

    def loop():
        time.sleep(60)
        if not (admin and basis and VA.montage_aan()):
            log("uit: beheerder, BASE_URL of montagemachine ontbreekt")
            return
        log("aan")
        while True:
            try:
                ronde(admin, basis)
                _gemeld.pop("ronde", None)
            except Exception as ex:
                _log_eens("ronde", f"ronde mislukt: {ex}")
            time.sleep(ELKE)
    threading.Thread(target=loop, daemon=True, name="filmplan").start()
