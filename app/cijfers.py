"""De cijferpagina en het weekrapport van Marcels eigen kanalen (dec 2026).

Post for Me geeft per filmpje de stand tot nu toe (weergaven, likes, volgers...), ook van filmpjes die Marcel zelf plaatste.
Het kantoor haalt die een paar keer per dag op en bewaart per week de laatste stand. Het verschil met de week ervoor is
wat er die week bij kwam. Van ShopReels komen alleen aantallen, nooit gegevens van een winkel.
Alle regels in het logboek beginnen met [CIJFERS]."""
import os
import threading
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from sqlalchemy import Column, Date, DateTime, Integer, String, UniqueConstraint

from . import plaatser as PL
from .models import Base, SessionLocal

ELKE = 6 * 3600
VELDEN = {"weergaven": "views", "bereik": "reach", "likes": "likes", "reacties": "comments", "gedeeld": "shares",
          "bewaard": "saved", "volgers": "follows"}
SHOPREELS_URL = "https://shopreelsapp.com/office-numbers"
WINKEL = ("winkels", "betalend", "filmpjes", "geplaatst")
_slot = threading.Lock()


class FilmStand(Base):
    """De stand van één filmpje aan het eind van een week. None = Post for Me gaf dat cijfer niet."""
    __tablename__ = "nocturo_cijfer_film"
    __table_args__ = (UniqueConstraint("week", "platform", "film_id"),)
    id = Column(Integer, primary_key=True)
    week = Column(Date, nullable=False, index=True)      # de maandag
    platform = Column(String(20), nullable=False)
    film_id = Column(String(120), nullable=False)
    account = Column(String(120), default="")
    tekst = Column(String(200), default="")
    link = Column(String(500), default="")
    geplaatst = Column(DateTime)
    weergaven = Column(Integer)
    bereik = Column(Integer)
    likes = Column(Integer)
    reacties = Column(Integer)
    gedeeld = Column(Integer)
    bewaard = Column(Integer)
    volgers = Column(Integer)
    bijgewerkt = Column(DateTime, default=datetime.utcnow)


class WinkelStand(Base):
    """ShopReels aan het eind van een week."""
    __tablename__ = "nocturo_cijfer_winkel"
    week = Column(Date, primary_key=True)
    winkels = Column(Integer)
    betalend = Column(Integer)
    filmpjes = Column(Integer)       # in totaal gemaakt
    geplaatst = Column(Integer)      # in totaal geplaatst
    bijgewerkt = Column(DateTime, default=datetime.utcnow)


def log(tekst: str):
    print(f"[CIJFERS] {tekst}", flush=True)


def maandag(d: date = None) -> date:
    d = d or datetime.now(ZoneInfo("Europe/Madrid")).date()
    return d - timedelta(days=d.weekday())


def _getal(x):
    return int(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else None


def _tijd(x):
    try:
        t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return t.astimezone(ZoneInfo("UTC")).replace(tzinfo=None) if t.tzinfo else t
    except ValueError:
        return None


# ---------- ophalen ----------
def _films(acc: dict) -> list:
    uit, cursor = [], None
    for _ in range(20):
        q = {"expand": "metrics", "limit": 50}
        if cursor:
            q["cursor"] = cursor
        d = PL._haal(f"/social-account-feeds/{acc['id']}", **q)
        uit += [f for f in d.get("data") or [] if isinstance(f, dict)]
        m = d.get("meta") or {}
        if not m.get("has_more") or not m.get("cursor") or m["cursor"] == cursor:
            break
        cursor = m["cursor"]
    return uit


def ophalen(week: date = None) -> int:
    """Zet de stand van nu in de rij van deze week. Een filmpje zonder cijfers houdt zijn vorige cijfers."""
    week, n, mis = week or maandag(), 0, []
    with _slot:
        for acc in PL.accounts():
            if not acc["goed"]:
                continue
            try:
                films = _films(acc)
            except Exception as ex:
                mis.append(acc["naam"])
                log(f"{acc['platform']} @{acc['naam']} ophalen mislukt: {ex}")
                continue
            with SessionLocal() as db:
                for f in films:
                    fid = str(f.get("platform_post_id") or "")[:120]
                    if not fid:
                        continue
                    x = db.query(FilmStand).filter_by(week=week, platform=acc["platform"], film_id=fid).first()
                    if not x:
                        x = FilmStand(week=week, platform=acc["platform"], film_id=fid)
                        db.add(x)
                    x.account = acc["naam"]
                    x.tekst = " ".join(str(f.get("caption") or "").split())[:200]
                    link = str(f.get("platform_url") or "")
                    x.link = link[:500] if link.startswith("https://") else ""
                    x.geplaatst = _tijd(f.get("posted_at"))
                    x.bijgewerkt = datetime.utcnow()
                    cijfers = f.get("metrics") if isinstance(f.get("metrics"), dict) else {}
                    for eigen, van in VELDEN.items():
                        v = _getal(cijfers.get(van))
                        if v is not None:
                            setattr(x, eigen, v)
                    n += 1
                db.commit()
                zonder = sum(1 for f in films if _getal((f.get("metrics") or {}).get("views")) is None)
            log(f"{acc['platform']} @{acc['naam']}: {len(films)} filmpjes" + (f", {zonder} zonder weergaven" if zonder else ""))
    winkels_ophalen(week)
    if mis:
        raise RuntimeError("niet opgehaald: " + ", ".join(mis))
    return n


def winkels_ophalen(week: date):
    sleutel = os.environ.get("OFFICE_NUMBERS_KEY", "").strip()
    if not sleutel:
        return
    try:
        r = requests.get(SHOPREELS_URL, headers={"Authorization": f"Bearer {sleutel}"}, timeout=30, allow_redirects=False)
        d = r.json() if r.status_code == 200 else {}
        waarden = {k: _getal(d.get(k)) for k in WINKEL}
        if None in waarden.values():
            raise RuntimeError(f"antwoord {r.status_code}")
        with SessionLocal() as db:
            db.merge(WinkelStand(week=week, bijgewerkt=datetime.utcnow(), **waarden))
            db.commit()
    except Exception as ex:
        log(f"ShopReels ophalen mislukt: {ex}")


# ---------- het rapport ----------
def nl(n) -> str:
    return "–" if n is None else f"{n:,}".replace(",", ".")


def _erbij(nu, eerder, nieuw):
    """Wat er bijkwam. Zonder stand van vorige week kan dat alleen bij een filmpje dat deze week geplaatst is."""
    if nu is None:
        return None
    if eerder is None:
        return nu if nieuw else None
    return max(0, nu - eerder)


def _week(db, week: date) -> dict:
    nu = db.query(FilmStand).filter_by(week=week).all()
    vorige = {(x.platform, x.film_id): x for x in db.query(FilmStand).filter_by(week=week - timedelta(days=7)).all()}
    films = []
    for x in nu:
        v = vorige.get((x.platform, x.film_id))
        nieuw = bool(x.geplaatst and x.geplaatst.date() >= week)
        erbij = {k: _erbij(getattr(x, k), getattr(v, k) if v else None, nieuw) for k in VELDEN}
        films.append({"x": x, "nieuw": nieuw, "erbij": erbij})
    films.sort(key=lambda f: (f["erbij"]["weergaven"] if vorige else f["x"].weergaven) or 0, reverse=True)
    som = lambda k: sum(f["erbij"][k] or 0 for f in films)
    return {"films": films, "vergelijk": bool(vorige), "nieuw": sum(f["nieuw"] for f in films),
            "erbij": {k: som(k) for k in VELDEN}, "totaal": {k: sum(getattr(f["x"], k) or 0 for f in films) for k in VELDEN},
            "meetbaar": any(f["x"].weergaven is not None for f in films)}


def _meer(n: int, eerder: int) -> str:
    if n == eerder:
        return "precies evenveel als de week ervoor"
    return f"{nl(abs(n - eerder))} {'meer' if n > eerder else 'minder'} dan de week ervoor"


def _keer(n: int, een: str, meer: str) -> str:
    return f"{nl(n)} {een if n == 1 else meer}"


def _kort(t: str) -> str:
    return t.rstrip(" .") if len(t) <= 60 else t[:59].rsplit(" ", 1)[0] + "…"


def rapport(db, week: date) -> dict:
    """Alles voor de pagina van één week, met een paar zinnen in gewone taal."""
    nu, eerder = _week(db, week), _week(db, week - timedelta(days=7))
    zinnen, films = [], nu["films"]
    if films and not nu["meetbaar"]:
        zinnen.append("Instagram geeft nog geen weergaven door.")
    elif films and not nu["vergelijk"]:
        zinnen.append(f"Dit is de beginstand: samen zijn je {len(films)} filmpjes {nl(nu['totaal']['weergaven'])} keer bekeken."
                      if len(films) != 1 else f"Dit is de beginstand: je filmpje is {nl(nu['totaal']['weergaven'])} keer bekeken.")
        zinnen.append(f"Het meest bekeken is \"{_kort(films[0]['x'].tekst) or 'zonder tekst'}\", met {nl(films[0]['x'].weergaven or 0)}.")
        zinnen.append("Vanaf volgende week zie je hier wat er elke week bij komt.")
    elif films:
        w = nu["erbij"]["weergaven"]
        zinnen.append(f"Je filmpjes zijn deze week {nl(w)} keer bekeken" + (f", {_meer(w, eerder['erbij']['weergaven'])}." if eerder["vergelijk"] else "."))
        if films[0]["erbij"]["weergaven"]:
            zinnen.append(f"Het beste filmpje was \"{_kort(films[0]['x'].tekst) or 'zonder tekst'}\", met {_keer(films[0]['erbij']['weergaven'], 'weergave', 'weergaven')}.")
        zinnen.append(f"Er kwamen {_keer(nu['nieuw'], 'nieuw filmpje', 'nieuwe filmpjes')} bij, en de filmpjes leverden {_keer(nu['erbij']['volgers'], 'volger', 'volgers')} op."
                      if nu["nieuw"] != 1 else f"Er kwam 1 nieuw filmpje bij, en de filmpjes leverden {_keer(nu['erbij']['volgers'], 'volger', 'volgers')} op.")
    winkel, winkel_eerder = db.get(WinkelStand, week), db.get(WinkelStand, week - timedelta(days=7))
    if winkel:
        zinnen.append(f"ShopReels staat in {_keer(winkel.winkels, 'winkel', 'winkels')}, waarvan {nl(winkel.betalend)} met een abonnement.")
    erbij = {k: max(0, getattr(winkel, k) - getattr(winkel_eerder, k)) for k in ("filmpjes", "geplaatst")} if winkel and winkel_eerder else None
    return {**nu, "week": week, "eind": week + timedelta(days=6), "zinnen": zinnen, "winkel": winkel, "winkel_erbij": erbij,
            "bijgewerkt": max((f["x"].bijgewerkt for f in films if f["x"].bijgewerkt), default=None)}


def weken(db) -> list:
    """De weken met cijfers, nieuwste eerst, met de weergaven die er die week bijkwamen."""
    uit = []
    for (w,) in db.query(FilmStand.week).distinct().order_by(FilmStand.week.desc()).limit(26):
        d = _week(db, w)
        uit.append({"week": w, "eind": w + timedelta(days=6), "vergelijk": d["vergelijk"], "nieuw": d["nieuw"],
                    "weergaven": d["erbij"]["weergaven"], "volgers": d["erbij"]["volgers"]})
    return uit


def start():
    def loop():
        time.sleep(90)
        while True:
            try:
                if PL.sleutel_aanwezig():
                    ophalen()
            except Exception as ex:
                log(f"ronde mislukt: {ex}")
            time.sleep(ELKE)
    threading.Thread(target=loop, daemon=True, name="cijfers").start()
