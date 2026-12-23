"""De plaatsmachine: zet Marcels eigen filmpjes rechtstreeks op zijn sociale media (dec 2026).

Aansturen: Claude zet filmpje + tekst + account in plaatsplan.json op GitHub, op de aparte branch "plaatsplan"
(een wijziging op main zou het kantoor elke keer herstarten). Het kantoor
leest dat plan elke paar minuten. Er gaat pas iets online als "akkoord" precies true is, en dat zet
Claude er alleen in nadat Marcel in het gesprek ja heeft gezegd op dat filmpje met die tekst.

Vangnetten:
- elk filmpje heeft een eigen id en gaat hoogstens één keer naar Post for Me (rij in de database vóór het versturen);
- het account moet precies het genoemde account zijn, anders gaat er niets uit;
- na "geldig_tot" wordt niet meer geplaatst (geen oude filmpjes die later opeens verschijnen);
- is niet zeker of het gelukt is, dan wordt het "onzeker" en nooit vanzelf opnieuw geprobeerd.
Alle regels in het logboek beginnen met [PLAATSEN].

Sinds 23 dec 2026 via Post for Me (vast bedrag per maand, samen met ShopReels) in plaats van Zernio. De accounts van
het kantoor dragen het kenmerk EIGEN; die van ShopReels dragen de naam van de winkel en worden hier nooit aangeraakt.
Na het inloggen komt iedereen eerst op shopreelsapp.com/postforme-callback; die stuurt door naar /beheer/plaatsen."""
import os
import re
import threading
import time
from datetime import date, datetime
from urllib.parse import parse_qsl, urljoin, urlsplit

import requests
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.exc import IntegrityError

from .models import Base, SessionLocal

BASIS = "https://api.postforme.dev/v1"
PLAN_URL = os.environ.get("PLAATSPLAN_URL", "https://raw.githubusercontent.com/mrclzwrs-ai/nocturo-offerte/plaatsplan/plaatsplan.json")
EIGEN = "nocturo-kantoor"
ADRESSEN = {"https://office.nocturoapps.com", "https://nocturo-offerte.onrender.com"}
PLATFORMS = {"instagram": "Instagram", "tiktok": "TikTok"}
KOPPELBAAR = {"instagram"}      # TikTok komt erbij als Instagram goed loopt
ELKE = 120                      # seconden tussen twee rondes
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
        x = db.get(Instelling, "postforme")
        eigen = ontsleutel(x.waarde) if x else ""
    return eigen or os.environ.get("POSTFORME_API_KEY", "").strip()


def sleutel_aanwezig() -> bool:
    return bool(sleutel())


def sleutel_bewaren(nieuw: str) -> str:
    """Probeert de sleutel eerst bij Post for Me en bewaart hem dan versleuteld. Geeft een melding, of leeg als het goed is.
    De sleutel zelf komt nooit in het logboek of terug op het scherm."""
    from .sa.klant import versleutel
    nieuw = "".join((nieuw or "").split())
    if not re.fullmatch(r"[A-Za-z0-9._-]{16,300}", nieuw) or nieuw.startswith("http"):
        return "Dit is geen sleutel van Post for Me. Kopieer hem nog eens."
    try:
        r = requests.get(BASIS + "/social-accounts", params={"limit": 1}, timeout=30,
                         headers={"Authorization": f"Bearer {nieuw}", "Accept": "application/json"})
    except requests.RequestException:
        return "Post for Me geeft nu geen antwoord. Probeer het zo nog eens."
    if r.status_code in (401, 403):
        return "Post for Me herkent deze sleutel niet. Kopieer hem nog eens, of maak een nieuwe."
    if r.status_code >= 400:
        return "Post for Me geeft nu geen goed antwoord. Probeer het zo nog eens."
    with SessionLocal() as db:
        db.merge(Instelling(naam="postforme", waarde=versleutel(nieuw)))
        db.commit()
    log("sleutel bewaard en goedgekeurd door Post for Me")
    log_accounts()
    return ""


def vorm(url: str) -> str:
    """Een adres voor het logboek: alleen server, pad en de namen van de velden, nooit de waarden."""
    d = urlsplit(url)
    return f"{d.netloc}{d.path}?{','.join(k for k, _ in parse_qsl(d.query, keep_blank_values=True))}{'#' + d.fragment if d.fragment else ''}"


def log_inlogroute():
    """Eenmalig bij het starten: langs welke adressen loopt het inloggen op een iPad? Eén ervan opent de Instagram-app."""
    for platform in ("instagram", "tiktok", "facebook", "youtube"):
        try:
            lijf = {"platform": platform, "external_id": EIGEN, "permissions": ["posts"]}
            if platform == "instagram":
                lijf["platform_data"] = {"instagram": {"connection_type": "instagram"}}
            url = str(requests.post(BASIS + "/social-accounts/auth-url", headers=_kop(), timeout=30, json=lijf).json().get("url") or "")
            log(f"route {platform} 0: {vorm(url)}")
            for i in range(1, 7):
                r = requests.get(url, timeout=20, allow_redirects=False, headers={"User-Agent": "Mozilla/5.0 (iPad; CPU OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1"})
                if not r.headers.get("location"):
                    log(f"route {platform} {i}: klaar {r.status_code}")
                    break
                url = urljoin(url, r.headers["location"])
                log(f"route {platform} {i}: {r.status_code} -> {vorm(url)}")
        except Exception as ex:
            log(f"route {platform} mislukt: {type(ex).__name__}")


def log_accounts():
    try:
        log("gekoppeld: " + (", ".join(f"{a['platform']} @{a['naam']}{'' if a['goed'] else ' (opnieuw inloggen)'}" for a in accounts()) or "niets"))
    except Exception as ex:
        log(f"accounts opvragen mislukt: {ex}")


def _kop() -> dict:
    return {"Authorization": f"Bearer {sleutel()}", "Accept": "application/json"}


def _fout(r) -> str:
    """De foutmelding van Post for Me."""
    try:
        m = r.json().get("message")
    except (ValueError, AttributeError):
        m = None
    return f"Post for Me {r.status_code}: {m or r.text}"[:300]


class NietGevonden(RuntimeError):
    pass


def _haal(pad: str, **params) -> dict:
    r = requests.get(BASIS + pad, headers=_kop(), params=params, timeout=30)
    if r.status_code == 404:
        raise NietGevonden(_fout(r))
    if r.status_code >= 400:
        raise RuntimeError(_fout(r))
    return r.json()


def _lijst(pad: str, **params) -> list:
    """Alle regels van een lijst, per 50."""
    uit = []
    for blad in range(50):
        regels = _haal(pad, limit=50, offset=blad * 50, **params).get("data") or []
        uit += regels
        if len(regels) < 50:
            return uit
    raise RuntimeError(f"Post for Me: de lijst {pad} houdt niet op")


def _id(d) -> str:
    return str((d or {}).get("id") or "")


# ---------- accounts ----------
def _account(a: dict) -> dict:
    # het antwoord bevat ook de inlogsleutels van het account: alleen deze velden gebruiken we
    return {"id": _id(a), "platform": "tiktok" if a.get("platform") == "tiktok_business" else a.get("platform") or "",
            "naam": _naam(a.get("username")), "goed": a.get("status") == "connected", "van": a.get("external_id") or ""}


def accounts() -> list:
    """De accounts van het kantoor zelf, nooit die van de ShopReels-winkels."""
    return [a for a in map(_account, _lijst("/social-accounts", external_id=EIGEN)) if a["id"] and a["van"] == EIGEN]


def koppel_link(platform: str, naam: str, adres: str = "") -> str:
    """De inlogpagina. Gekoppeld wordt het account dat in deze browser open staat; welk account het moet zijn
    onthouden we, zodat koppel_melding een verkeerd account meteen weer kan loskoppelen."""
    lijf = {"platform": platform, "external_id": EIGEN, "permissions": ["posts"]}
    if platform == "instagram":
        lijf["platform_data"] = {"instagram": {"connection_type": "instagram"}}
    r = requests.post(BASIS + "/social-accounts/auth-url", headers=_kop(), timeout=30, json=lijf)
    if r.status_code >= 400:
        raise RuntimeError(_fout(r))
    url = str(r.json().get("url") or "")
    if not url.startswith("https://"):
        raise RuntimeError("Post for Me gaf geen inlogpagina terug")
    # Instagram houdt alleen /oauth/authorize/ mét schuine streep in de browser; zonder streep opent een iPhone of iPad
    # de Instagram-app ("Het profiel dat je zoekt bestaat niet"). Zie apple-app-site-association van instagram.com.
    url = re.sub(r"^(https://(?:www\.)?instagram\.com/oauth/authorize)(?=[?#]|$)", r"\1/", url)
    with SessionLocal() as db:
        db.merge(Instelling(naam="koppelen", waarde=f"{platform}:{_naam(naam)}"))
        db.merge(Instelling(naam="koppelen_adres", waarde=adres))
        db.commit()
    return url


def terug_adres(hier: str) -> str:
    """Het kantoor heeft twee adressen en je bent er maar op één ingelogd: geeft het adres waar het koppelen begon,
    of leeg als je daar al bent."""
    with SessionLocal() as db:
        x = db.get(Instelling, "koppelen_adres")
        adres = x.waarde if x else ""
    return adres if adres in ADRESSEN and hier in ADRESSEN and adres != hier else ""


def koppel_melding(q) -> tuple:
    """(tekst, soort) bij terugkomst van het inloggen, of ("", "") als er niets te melden is."""
    if "isSuccess" not in q:
        return "", ""
    with SessionLocal() as db:
        x = db.get(Instelling, "koppelen")
        platform, _, gevraagd = (x.waarde if x else "").partition(":")
    fout = str(q.get("error") or "")[:200]
    nieuw = []
    for aid in [i for i in str(q.get("accountIds") or "").split(",") if re.fullmatch(r"[\w-]{1,80}", i)][:20]:
        a = _account(_haal(f"/social-accounts/{aid}"))
        if a["van"] == EIGEN and a["goed"]:
            nieuw.append(a)
    if not nieuw:
        log(f"koppelen niet gelukt: {platform} | {fout}")
        if re.search("denied|cancel", fout, re.I):
            return "Er is geen toestemming gegeven, dus er is niets gekoppeld.", "fout"
        if "external id already exists" in fout.lower():
            return "Dit account is al gekoppeld aan een winkel in ShopReels. Zeg het tegen Claude.", "fout"
        return "Koppelen is niet gelukt. Zeg het tegen Claude, die kan zien wat er misging.", "fout"
    if platform == "instagram" and gevraagd and all(a["naam"] != gevraagd for a in nieuw):
        for a in nieuw:
            # alleen weer loskoppelen als het plan dit account nergens voor gebruikt
            if a["naam"] not in _in_gebruik():
                r = requests.post(f"{BASIS}/social-accounts/{a['id']}/disconnect", headers=_kop(), timeout=30)
                if r.status_code >= 400:
                    raise RuntimeError(_fout(r))
        log(f"verkeerd account: {nieuw[0]['naam']} in plaats van {gevraagd}")
        return (f"Er stond een ander Instagram-account open: @{nieuw[0]['naam']}. @{gevraagd} is dus nog niet gekoppeld. "
                "Wissel eerst op instagram.com naar het goede account en probeer het nog eens."), "fout"
    log("gekoppeld: " + ", ".join(f"{a['platform']} @{a['naam']}" for a in nieuw))
    return ", ".join("@" + a["naam"] for a in nieuw) + " is gekoppeld.", "ok"


def _in_gebruik() -> set:
    try:
        return {_naam(i.get("account")) for i in lees_plan() if isinstance(i, dict)}
    except Exception:
        return set()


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
    """Eén verzoek aan Post for Me. Geeft {status, post_id, link, fout}."""
    lijf = {"caption": item["tekst"].strip(), "external_id": item["id"], "media": [{"url": item["film"]}], "social_accounts": [account_id],
            "platform_configurations": {"instagram": {"placement": "reels", "share_to_feed": True}, "tiktok": {"privacy_status": "public"}}}
    try:
        r = requests.post(BASIS + "/social-posts", headers=_kop(), json=lijf, timeout=(15, 120))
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
    if not _id(d):
        raise Onzeker("geen nummer van het bericht teruggekregen")
    # Post for Me plaatst daarna zelf: de uitslag komt bij het navragen
    return {"status": "bezig", "post_id": _id(d), "link": "", "fout": ""}


def _uitslag(post_id: str) -> dict:
    """Hoe het met een verstuurd filmpje staat: {"status": "bezig"} zolang er nog geen uitslag is."""
    regels = [r for r in _haal("/social-post-results", post_id=post_id, limit=10).get("data") or [] if str(r.get("post_id")) == post_id]
    if not regels:
        return {"status": "bezig"}
    u = regels[0]
    if u.get("success") is True:
        return {"status": "geplaatst", "link": str((u.get("platform_data") or {}).get("url") or ""), "fout": ""}
    f = u.get("error")
    f = f.get("message") or str(f) if isinstance(f, dict) else str(f or "mislukt")
    return {"status": "mislukt", "fout": f[:500]}


def _bewaar(db, p: Plaatsing, uit: dict):
    for k in ("status", "post_id", "link", "fout"):
        if k in uit:
            setattr(p, k, uit[k])
    db.commit()
    log(f"{p.plan_id} | {p.platform} @{p.account} | {p.status} | {p.link or p.fout or '-'}")


def navragen(db):
    """Filmpjes die nog onderweg waren: vraag Post for Me hoe het staat."""
    for p in db.query(Plaatsing).filter(Plaatsing.status == "bezig").all():
        oud = (datetime.utcnow() - p.created_at).total_seconds()
        if not p.post_id:
            if oud > 900:       # het kantoor is herstart midden in het versturen
                _bewaar(db, p, {"status": "onzeker", "fout": "onderbroken tijdens het versturen; eerst op het account kijken"})
            continue
        try:
            uit = _uitslag(p.post_id)
        except NietGevonden as ex:
            uit = {"status": "onzeker", "fout": str(ex)}
        if uit["status"] == "bezig" and oud > 6 * 3600:
            uit = {"status": "onzeker", "fout": "na zes uur nog geen uitslag; eerst op het account kijken"}
        if uit["status"] != "bezig":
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
            log("aan" if sleutel_aanwezig() else "uit: de sleutel van Post for Me ontbreekt nog")
            if sleutel_aanwezig():
                log_accounts()
                log_inlogroute()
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
