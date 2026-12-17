"""De plaatsmachine: zet Marcels eigen filmpjes rechtstreeks op zijn sociale media (dec 2026).

Aansturen: Claude zet filmpje + tekst + account in plaatsplan.json op GitHub, op de aparte branch "plaatsplan"
(een wijziging op main zou het kantoor elke keer herstarten). Het kantoor
leest dat plan elke paar minuten. Er gaat pas iets online als "akkoord" precies true is, en dat zet
Claude er alleen in nadat Marcel in het gesprek ja heeft gezegd op dat filmpje met die tekst.

Vangnetten:
- elk filmpje heeft een eigen id en gaat hoogstens één keer naar Zernio (rij in de database vóór het versturen);
- het account moet precies het genoemde account zijn, anders gaat er niets uit;
- na "geldig_tot" wordt niet meer geplaatst (geen oude filmpjes die later opeens verschijnen);
- is niet zeker of het gelukt is, dan wordt het "onzeker" en nooit vanzelf opnieuw geprobeerd.
Alle regels in het logboek beginnen met [PLAATSEN]."""
import os
import re
import threading
import time
import uuid
from datetime import date, datetime

import requests
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.exc import IntegrityError

from .models import Base, SessionLocal

BASIS = "https://api.zernio.com/v2"
PLAN_URL = os.environ.get("PLAATSPLAN_URL", "https://raw.githubusercontent.com/mrclzwrs-ai/nocturo-offerte/plaatsplan/plaatsplan.json")
PROFIEL = "nocturo-kantoor"
PLATFORMS = {"instagram": "Instagram", "tiktok": "TikTok"}
KOPPELBAAR = {"instagram"}      # TikTok komt erbij als Instagram goed loopt
ELKE = 120                      # seconden tussen twee rondes
WACHT = 2                       # seconden tussen twee keer navragen of een klus bij Zernio klaar is
MAX_HASHTAGS = 5
_laatste_log = {}


class Plaatsing(Base):
    """Eén filmpje op één account. De unieke plan_id zorgt dat het nooit twee keer gaat."""
    __tablename__ = "nocturo_plaatsing"
    id = Column(Integer, primary_key=True)
    plan_id = Column(String(120), unique=True, nullable=False)
    platform = Column(String(20), default="")
    account = Column(String(120), default="")
    status = Column(String(20), default="bezig")     # bezig / geplaatst / mislukt / onzeker
    post_id = Column(String(120), default="")
    link = Column(String(500), default="")
    fout = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class Instelling(Base):
    """Instellingen die Marcel zelf in het kantoor invult. De waarde staat versleuteld in de database."""
    __tablename__ = "nocturo_instelling"
    naam = Column(String(60), primary_key=True)
    waarde = Column(Text, default="")


class Onzeker(Exception):
    """Het verzoek is weg, maar we weten niet of het filmpje online staat."""


def log(tekst: str):
    print(f"[PLAATSEN] {tekst}", flush=True)


def _log_eens(sleutel: str, tekst: str):
    """Dezelfde melding niet elke twee minuten herhalen."""
    if _laatste_log.get(sleutel) != tekst:
        _laatste_log[sleutel] = tekst
        log(tekst)


def sleutel() -> str:
    """De sleutel uit het plakveld op de beheerpagina, anders die van de server."""
    from .sa.klant import ontsleutel
    with SessionLocal() as db:
        x = db.get(Instelling, "zernio")
        eigen = ontsleutel(x.waarde) if x else ""
    return eigen or os.environ.get("ZERNIO_API_KEY", "").strip()


def sleutel_aanwezig() -> bool:
    return bool(sleutel())


def sleutel_bewaren(nieuw: str) -> str:
    """Probeert de sleutel eerst bij Zernio en bewaart hem dan versleuteld. Geeft een melding, of leeg als het goed is.
    De sleutel zelf komt nooit in het logboek of terug op het scherm."""
    from .sa.klant import versleutel
    nieuw = "".join((nieuw or "").split())
    if not re.fullmatch(r"sk_[A-Za-z0-9_-]{20,200}", nieuw):
        return "Dit is geen sleutel van Zernio. Hij begint met sk_ en is lang. Kopieer hem nog eens."
    try:
        r = requests.get(BASIS + "/profiles", headers={"Authorization": f"Bearer {nieuw}", "Accept": "application/json"}, timeout=30)
    except requests.RequestException:
        return "Zernio geeft nu geen antwoord. Probeer het zo nog eens."
    if r.status_code in (401, 403):
        return "Zernio herkent deze sleutel niet. Kopieer hem nog eens, of maak een nieuwe."
    if r.status_code >= 400:
        return "Zernio geeft nu geen goed antwoord. Probeer het zo nog eens."
    with SessionLocal() as db:
        db.merge(Instelling(naam="zernio", waarde=versleutel(nieuw)))
        db.commit()
    log("sleutel bewaard en goedgekeurd door Zernio")
    log_accounts()
    return ""


def log_accounts():
    try:
        log("gekoppeld bij Zernio: " + (", ".join(
            f"{a['platform']} @{a['naam']} [{a['van'] or '?'}, sinds {a['sinds'] or '?'}]{'' if a['goed'] else ' (opnieuw inloggen)'}" for a in alle_accounts()) or "niets"))
    except Exception as ex:
        log(f"accounts opvragen mislukt: {ex}")


def _kop(extra=None) -> dict:
    return {"Authorization": f"Bearer {sleutel()}", "Accept": "application/json", **(extra or {})}


def _eenmalig() -> dict:
    """Versie 2 van Zernio eist bij maken en weghalen een eigen nummer per verzoek."""
    return {"Idempotency-Key": str(uuid.uuid4())}


def _fout(r) -> str:
    """De foutmelding van Zernio: code en uitleg."""
    try:
        e = r.json().get("error")
    except (ValueError, AttributeError):
        e = None
    uitleg = f"{e.get('code', '')}: {e.get('message', '')}" if isinstance(e, dict) else r.text
    return f"Zernio {r.status_code}: {uitleg}"[:300]


def _haal(pad: str, **params) -> dict:
    r = requests.get(BASIS + pad, headers=_kop(), params=params, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(_fout(r))
    return r.json()


def _lijst(pad: str, **params) -> list:
    """Alle regels van een lijst; Zernio geeft er hoogstens 100 per keer."""
    uit, verder = [], {}
    for _ in range(50):
        d = _haal(pad, limit=100, **params, **verder)
        uit += d.get("data") or []
        blad = d.get("pagination") or {}
        if not blad.get("hasMore") or not blad.get("nextCursor"):
            return uit
        verder = {"cursor": blad["nextCursor"]}
    raise RuntimeError(f"Zernio: de lijst {pad} houdt niet op")


def _id(d) -> str:
    return str((d or {}).get("id") or "")


# ---------- accounts ----------
def profiel_id() -> str:
    """Het eigen vakje van het kantoor bij Zernio, los van de ShopReels-winkels."""
    for p in _lijst("/profiles"):
        if p.get("name") == PROFIEL:
            return _id(p)
    r = requests.post(BASIS + "/profiles", headers=_kop(_eenmalig()), json={"name": PROFIEL}, timeout=30)
    d = r.json() if r.content else {}
    pid = ((d.get("error") or {}).get("details") or {}).get("existingProfileId") if r.status_code == 409 else _id(d)
    if not pid:
        raise RuntimeError(f"Zernio gaf geen profiel terug ({r.status_code})")
    return str(pid)


def accounts() -> list:
    lijst = _lijst("/accounts", profileId=profiel_id())
    return [{"id": _id(a), "platform": a.get("platform") or "", "naam": _naam(a.get("username")),
             "goed": _goed(a)}
            for a in lijst if _id(a)]


def alle_accounts() -> list:
    """Alles wat aan deze Zernio hangt (ook van ShopReels), om te zien wat een extra account kost."""
    namen = {_id(p): str(p.get("name") or "") for p in _lijst("/profiles")}
    return [{"id": _id(a), "platform": a.get("platform") or "", "naam": _naam(a.get("username")), "goed": _goed(a),
             "van": namen.get(str(a.get("profileId") or ""), ""), "sinds": str(a.get("createdAt") or "")[:10]}
            for a in _lijst("/accounts")]


def loskoppelen(account_id: str, naam: str) -> str:
    """Haalt één account bij Zernio weg. De naam moet kloppen met het id, anders gebeurt er niets."""
    a = next((x for x in alle_accounts() if x["id"] == account_id), None)
    if not a or a["naam"] != _naam(naam):
        return "Dit account staat niet meer in de lijst."
    r = requests.delete(f"{BASIS}/accounts/{account_id}", headers=_kop(_eenmalig()), timeout=30)
    fout = _fout(r) if r.status_code >= 400 else _klus_fout(r.json())
    if fout:
        log(f"loskoppelen mislukt: {a['platform']} @{a['naam']} | {fout}")
        return "Loskoppelen lukte niet. Zeg het tegen Claude, die kan zien wat er misging."
    log(f"losgekoppeld: {a['platform']} @{a['naam']} (van {a['van'] or '?'})")
    return ""


def _klus_fout(klus: dict) -> str:
    """Loskoppelen is bij Zernio een klus die nog even doorloopt. Wacht kort op de uitslag; leeg als het goed is.
    Duurt het langer, dan maakt Zernio hem zelf af."""
    for _ in range(10):
        if klus.get("status") == "succeeded":
            return ""
        if klus.get("status") == "failed":
            return "; ".join(str(e.get("message") or "") for e in klus.get("errors") or [])[:300] or "mislukt"
        time.sleep(WACHT)
        klus = _haal(f"/jobs/{klus['id']}")
    return ""


def _goed(a: dict) -> bool:
    """Kan er nu op geplaatst worden?"""
    return a.get("status") == "connected" and a.get("isEnabled") is not False and not a.get("needsReconnection")


def koppel_link(platform: str, terug: str, naam: str = "", opnieuw: bool = False) -> str:
    """De inlogpagina. Gewoon: het account dat in deze browser open staat, zonder wachtwoord. opnieuw=True:
    Instagram vraagt naam en wachtwoord. Een ander account dan het gevraagde wordt in beide gevallen geweigerd."""
    extra = {"forceReauth": True} if platform == "instagram" and opnieuw else {}
    if _naam(naam):
        extra["expectedUsername"] = _naam(naam)
    r = requests.post(BASIS + "/connections", headers=_kop(), timeout=30,
                      json={"platform": platform, "profileId": profiel_id(), "redirectUrl": terug, **extra})
    if r.status_code >= 400:
        raise RuntimeError(_fout(r))
    d = r.json()
    if d.get("status") == "connected":      # Zernio had de toestemming nog: er is geen inlogpagina nodig
        return terug + "?connected=" + platform
    url = str(d.get("authUrl") or "")
    if not url.startswith("https://"):
        raise RuntimeError("Zernio gaf geen inlogpagina terug")
    return url


def koppel_melding(q) -> tuple:
    """(tekst, soort) bij terugkomst van het inloggen, of ("", "") als er niets te melden is."""
    if q.get("error"):
        log(f"koppelen niet gelukt: {q.get('platform', '')} | {q.get('error')} | {str(q.get('error_message') or '')[:200]}")
        if q.get("error") == "account_mismatch":
            return "Er stond een ander Instagram-account open dan je had ingevuld. Er is niets gekoppeld. Zet het vinkje bij \"meer dan één account\" aan en probeer het nog eens.", "fout"
        if q.get("error") == "oauth_denied":
            return "Er is geen toestemming gegeven, dus er is niets gekoppeld.", "fout"
        return "Koppelen is niet gelukt. Zeg het tegen Claude, die kan zien wat er misging.", "fout"
    if q.get("connected"):
        log(f"gekoppeld: {q.get('connected')} @{_naam(q.get('username'))}")
        return f"@{_naam(q.get('username'))} is gekoppeld." if q.get("username") else "Het account is gekoppeld.", "ok"
    return "", ""


def _naam(x) -> str:
    return str(x or "").strip().lstrip("@").lower()


# ---------- het plan ----------
def controleer(item: dict) -> str:
    """Geeft een foutmelding, of leeg als het filmpje compleet is."""
    if not isinstance(item, dict):
        return "regel is geen filmpje"
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,100}", str(item.get("id") or "")):
        return "geen goed id"
    if item.get("platform") not in PLATFORMS:
        return "onbekend platform"
    if not _naam(item.get("account")):
        return "geen account"
    if not str(item.get("film") or "").startswith("https://"):
        return "geen filmpje"
    tekst = str(item.get("tekst") or "").strip()
    if not tekst:
        return "geen tekst"
    if len(tekst) > 2200:
        return "tekst te lang"
    if len(re.findall(r"#\w+", tekst)) > MAX_HASHTAGS:
        return f"meer dan {MAX_HASHTAGS} hashtags"
    try:
        date.fromisoformat(str(item.get("geldig_tot") or ""))
    except ValueError:
        return "geen goede einddatum"
    return ""


def lees_plan() -> list:
    r = requests.get(PLAN_URL, timeout=20, headers={"Cache-Control": "no-cache"})
    r.raise_for_status()
    items = r.json().get("filmpjes")
    if not isinstance(items, list):
        raise RuntimeError("plaatsplan.json heeft geen lijst met filmpjes")
    gezien = set()
    for it in items:
        pid = it.get("id") if isinstance(it, dict) else None
        if pid in gezien:
            raise RuntimeError(f"id {pid} staat twee keer in het plan")
        gezien.add(pid)
    return items


# ---------- plaatsen ----------
def _verstuur(item: dict, account_id: str) -> dict:
    """Eén verzoek aan Zernio. Geeft {status, post_id, link, fout}."""
    try:
        r = requests.post(
            BASIS + "/posts",
            headers=_kop({"Idempotency-Key": str(uuid.uuid5(uuid.NAMESPACE_URL, "nocturo-plaatsing:" + item["id"]))}),
            json={"content": item["tekst"].strip(), "mediaItems": [{"type": "video", "url": item["film"]}],
                  "platforms": [{"platform": item["platform"], "accountId": account_id}], "publishNow": True},
            timeout=(15, 600))
    except requests.ConnectTimeout as ex:
        return {"status": "mislukt", "fout": f"geen verbinding: {ex}"}
    except requests.RequestException as ex:
        raise Onzeker(f"geen antwoord gekregen: {type(ex).__name__}")
    try:
        d = r.json()
    except ValueError:
        d = {}
    if r.status_code >= 500 or r.status_code == 409:
        raise Onzeker(_fout(r))
    if r.status_code >= 400:
        return {"status": "mislukt", "fout": _fout(r)}
    # versie 2 antwoordt meteen (202) en plaatst daarna: de uitslag komt bij het navragen
    return _uitslag(d)


def _uitslag(post: dict) -> dict:
    deel = (post.get("platforms") or [{}])[0] or {}
    uit = {"post_id": _id(post), "link": str(deel.get("platformPostUrl") or ""), "fout": ""}
    staat = deel.get("status") or post.get("status")
    if staat == "published":
        return {**uit, "status": "geplaatst"}
    if staat in ("failed", "cancelled"):
        return {**uit, "status": "mislukt", "fout": str((deel.get("error") or {}).get("message") or "mislukt")[:500]}
    # nog bezig, of Zernio probeert het zelf nog eens: later navragen, niet opnieuw versturen
    return {**uit, "status": "bezig" if uit["post_id"] else "onzeker", "fout": f"stand bij Zernio: {staat}"}


def _bewaar(db, p: Plaatsing, uit: dict):
    for k in ("status", "post_id", "link", "fout"):
        if k in uit:
            setattr(p, k, uit[k])
    db.commit()
    log(f"{p.plan_id} | {p.platform} @{p.account} | {p.status} | {p.link or p.fout or '-'}")


def navragen(db):
    """Filmpjes die nog onderweg waren: vraag Zernio hoe het staat."""
    for p in db.query(Plaatsing).filter(Plaatsing.status == "bezig").all():
        oud = (datetime.utcnow() - p.created_at).total_seconds()
        if not p.post_id:
            if oud > 900:       # het kantoor is herstart midden in het versturen
                _bewaar(db, p, {"status": "onzeker", "fout": "onderbroken tijdens het versturen; eerst op het account kijken"})
            continue
        uit = _uitslag(_haal(f"/posts/{p.post_id}"))
        if uit["status"] in ("geplaatst", "mislukt"):
            _bewaar(db, p, uit)


def ronde(vandaag: date | None = None):
    """Eén keer het plan nalopen en hoogstens één filmpje plaatsen."""
    vandaag = vandaag or date.today()
    with SessionLocal() as db:
        navragen(db)
        gedaan = {x.plan_id for x in db.query(Plaatsing).all()}
        lijst = None
        for item in lees_plan():
            fout = controleer(item)
            if fout:
                _log_eens(str(item)[:80], f"overgeslagen: {fout}")
                continue
            pid = item["id"]
            if pid in gedaan or item.get("akkoord") is not True:
                continue
            if date.fromisoformat(item["geldig_tot"]) < vandaag:
                _log_eens(pid, f"{pid} | verlopen, niet geplaatst")
                continue
            if lijst is None:
                lijst = accounts()
            goed = [a for a in lijst if a["platform"] == item["platform"] and a["naam"] == _naam(item["account"]) and a["goed"]]
            if len(goed) != 1:
                _log_eens(pid, f"{pid} | account @{_naam(item['account'])} is niet (goed) gekoppeld, niet geplaatst")
                continue
            p = Plaatsing(plan_id=pid, platform=item["platform"], account=_naam(item["account"]))
            db.add(p)
            try:
                db.commit()          # eerst vastleggen, dan pas versturen
            except IntegrityError:   # een andere kopie van het kantoor was net eerder
                db.rollback()
                continue
            log(f"{pid} | versturen naar {item['platform']} @{p.account}")
            try:
                uit = _verstuur(item, goed[0]["id"])
            except Onzeker as ex:
                uit = {"status": "onzeker", "fout": str(ex)[:500]}
            _bewaar(db, p, uit)
            return


def overzicht(db) -> list:
    """Voor de beheerpagina: elk filmpje met zijn eigen tekst en stand."""
    rijen = {x.plan_id: x for x in db.query(Plaatsing).all()}
    uit = []
    for item in lees_plan():
        if not isinstance(item, dict):
            continue
        p, fout = rijen.get(item.get("id")), controleer(item)
        stand = p.status if p else "fout" if fout else "klaar om te plaatsen" if item.get("akkoord") is True else "wacht op jouw ja"
        uit.append({"titel": item.get("titel") or item.get("id"), "film": item.get("film") or "", "tekst": item.get("tekst") or "",
                    "account": _naam(item.get("account")), "platform": PLATFORMS.get(item.get("platform"), "?"),
                    "stand": stand, "link": p.link if p else "", "fout": (p.fout if p and p.status != "geplaatst" else fout) or ""})
    return uit


def start():
    def loop():
        time.sleep(45)
        try:
            log("aan" if sleutel_aanwezig() else "uit: de sleutel van Zernio ontbreekt nog")
            if sleutel_aanwezig():
                log_accounts()
        except Exception as ex:
            log(f"start mislukt: {ex}")
        while True:
            try:
                if sleutel_aanwezig():
                    ronde()
                    _laatste_log.pop("ronde", None)
            except Exception as ex:
                _log_eens("ronde", f"ronde mislukt: {ex}")
            time.sleep(ELKE)
    threading.Thread(target=loop, daemon=True, name="plaatser").start()
