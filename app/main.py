import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import ai
from .calc import lines_of, notes_of, totals
from .i18n import LANGS, LANG_NAMES, STEPS, d, date_str, money, number, t
from .mailer import mail_ready, send_quote_mail
from .models import AppSub, Company, EigenStem, StripeEvent, StripeSub, Media, Product, Quote, SAProfiel, SALead, SessionLocal, Video, VideoExtra, WebsiteCheck, init_db, TRIAL_DAYS
from . import check as WC
from .vragen import vragen_in
from .handleiding import handleiding_in
from . import video as VA
from .sa import klant as SA
from . import kantoor as K
from . import logboek as LB
from . import plaatser as PL
from . import cijfers as CF
from . import websitecijfer as WG
from .seed import DEMO_EMAIL, ensure_demo

BASE_DIR = Path(__file__).resolve().parent
SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-" + secrets.token_hex(16)
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").strip().lower()
BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")

app = FastAPI(title="Nocturo Offerte", docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, same_site="lax",
                   https_only=os.environ.get("HTTPS_ONLY", "0") == "1", max_age=60 * 60 * 24 * 30)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")

STATUSES = ["concept", "verstuurd", "akkoord", "afgewezen"]


@app.on_event("startup")
def _startup():
    init_db()
    with SessionLocal() as db:
        ensure_demo(db)
        _vrienden_accounts(db)
    try:
        WC.herstel_na_herstart()
    except Exception as ex:
        print("Checks herstarten mislukt:", ex)
    try:
        from . import klanten as KLT
        KLT.herstel_na_herstart()
    except Exception as ex:
        print("Klanten herstarten mislukt:", ex)
    LB.start_dagelijks()
    PL.start()
    CF.start()
    from . import filmplan as FP
    FP.start()
    VA.start_kloon_opruimer()
    try:
        SA.eigen_profiel_klaarzetten()
        if os.environ.get("SA_PROEF_NU", "").strip() == "1":
            _eigen_ronde_straks()
    except Exception as ex:
        print("Search & Analyze eigen profiel mislukt:", ex, flush=True)


def _eigen_ronde_straks():
    """Eenmalige ronde voor de beheerder kort na het opstarten (om een proef te draaien)."""
    import threading as _th
    import time as _time

    def _doe():
        _time.sleep(45)
        with SessionLocal() as db:
            c = db.query(Company).filter(Company.email == ADMIN_EMAIL).first()
        if c:
            print("S&A proefronde voor de beheerder gestart", flush=True)
            SA.ronde(c.id)
            print("S&A proefronde voor de beheerder klaar", flush=True)
    _th.Thread(target=_doe, daemon=True).start()


# Vaste gratis vriendenaccounts die Marcel via Claude laat aanmaken.
# Alleen aanmaken als ze nog niet bestaan; bestaande accounts blijven ongemoeid.
VRIENDEN = [
    {"email": "robin@nocturoapps.com", "name": "Robin Heutink",
     "pw_hash": "scrypt$2UGgitZQyg1pf2/kVjvyBw==$7+c/as14ID1xl4a4Qjj7xHyDK7+jVtvKIv5GzKJLwj3RjwDQr6dnbh1niMJjs2OdK70fMQQhRGIRm2uRzWxgWw=="},
    {"email": "ronald@nocturoapps.com", "name": "Ronald",
     "pw_hash": "scrypt$Y4aeyVoI1bS5rDwfyedHMw==$aBYy8jtbVdwglSZ0y0l60rgXONjAGqY/4OXNqGqcB7vSqbWVetjZzuaaDUPcqVJlUX+IFKkyFjE8QAX/t2DaUg=="},
    {"email": "marx@nocturoapps.com", "name": "Marx",
     "pw_hash": "scrypt$b6ZvuyMxqdm4s7AE3kFDyQ==$rQhecMMezYloRG1Yto3HGvsC9Mg7ckmWJrcT8hUX2qTD4slHlWt61QzQ1tAIwkYBimtp39TYtnY+BlsNHGQGUg=="},
]


def _vrienden_accounts(db):
    try:
        # Eerder per ongeluk als "mark" aangemaakt; de naam is Marx (met een x).
        oud = db.query(Company).filter(Company.email == "mark@nocturoapps.com").first()
        if oud and not db.query(Company).filter(Company.email == "marx@nocturoapps.com").first():
            oud.email, oud.name = "marx@nocturoapps.com", "Marx"
            db.commit()
        for v in VRIENDEN:
            c = db.query(Company).filter(Company.email == v["email"]).first()
            if c:
                continue
            c = Company(email=v["email"], password_hash=v["pw_hash"], name=v["name"], lang="nl",
                        country="Nederland")
            db.add(c)
            db.flush()
            db.add(AppSub(company_id=c.id, app=K.VRIEND, status="actief"))
            db.commit()
            print("Vriendenaccount aangemaakt:", v["email"])
    except Exception as ex:
        db.rollback()
        print("Vriendenaccount aanmaken mislukt:", ex)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------- wachtwoorden ----------
def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, s, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(s), n=2 ** 14, r=8, p=1)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:
        return False


# ---------- hulpjes ----------
def ui_lang(request: Request, company=None) -> str:
    if company is not None:
        return company.lang or "nl"
    lang = request.session.get("lang")
    if lang in LANGS:
        return lang
    accept = (request.headers.get("accept-language") or "").lower()
    for code in LANGS:
        if accept.startswith(code):
            return code
    return "nl"


def current_company(request: Request, db) -> Company | None:
    cid = request.session.get("cid")
    if not cid:
        return None
    c = db.get(Company, cid)
    if c:
        from .verbruik import voor as _verbruik_voor
        _verbruik_voor(c.id)
    if not c or not c.is_active:
        request.session.clear()
        return None
    # Offerte staat ook aan via de hele control room, een los Offerte-abonnement of als beheerder
    subs = {x.app: x.status for x in db.query(AppSub).filter(AppSub.company_id == c.id).all()}
    c._extra_toegang = (subs.get("controlroom") == "actief" or subs.get("offerte") == "actief"
                        or any(subs.get(m) == "actief" for m in K.MAAT_KEYS)
                        or K.is_vriend(subs)
                        or bool(ADMIN_EMAIL and c.email == ADMIN_EMAIL))
    return c


def need_company(request: Request, db) -> Company:
    c = current_company(request, db)
    if not c:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return c


def base_url(request: Request) -> str:
    return BASE_URL or str(request.base_url).rstrip("/")


def render(request: Request, name: str, company=None, lang=None, **ctx):
    lang = lang or ui_lang(request, company)
    flash = request.session.pop("flash", None)
    ctx.update(
        request=request, c=company, lang=lang, langs=LANGS, lang_names=LANG_NAMES,
        T=lambda k, **kw: t(k, lang, **kw), MONEY=lambda v: money(v, lang), NUM=lambda v: number(v, lang),
        DATE=lambda v: date_str(v, lang), K=lambda k, **kw: K.k(k, lang, **kw), flash=flash, steps=STEPS.get(lang, STEPS['nl']), is_admin=bool(company and ADMIN_EMAIL and company.email == ADMIN_EMAIL),
    )
    return templates.TemplateResponse(request, name, ctx)


def flash(request: Request, msg: str, kind: str = "ok"):
    request.session["flash"] = {"msg": msg, "kind": kind}


def go(url: str):
    return RedirectResponse(url, status_code=303)


def own_quote(db, company, qid: int) -> Quote:
    q = db.get(Quote, qid)
    if not q or q.company_id != company.id:
        raise HTTPException(404)
    return q


def parse_float(v, default=0.0):
    try:
        return float(str(v).replace(",", ".").strip())
    except (TypeError, ValueError):
        return default


# eenvoudige rem tegen misbruik van de AI (vooral in de demo)
_ai_hits: dict = {}


def ai_allowed(key: str, limit: int) -> bool:
    now = time.time()
    hits = [h for h in _ai_hits.get(key, []) if now - h < 3600]
    if len(hits) >= limit:
        _ai_hits[key] = hits
        return False
    hits.append(now)
    _ai_hits[key] = hits
    return True


# ---------- PDF ----------
def quote_pdf(request: Request, q: Quote) -> bytes:
    from weasyprint import HTML

    c = q.company
    ql = q.lang or "nl"
    lines = lines_of(q)
    html = templates.get_template("quote_doc.html").render(
        c=c, q=q, ql=ql, lines=lines, tot=totals(lines), accent=c.accent or "#0F8B78",
        public_url=f"{base_url(request)}/q/{q.token}",
        D=lambda k, **kw: d(k, ql, **kw), MONEY=lambda v: money(v, ql), NUM=lambda v: number(v, ql),
        DATE=lambda v: date_str(v, ql),
    )
    return HTML(string=html, base_url=str(BASE_DIR)).write_pdf()


def pdf_name(q: Quote) -> str:
    safe = "".join(ch for ch in q.number if ch.isalnum() or ch in "-_")
    return f"{d('quote', q.lang).capitalize()}-{safe}.pdf"


# ---------- algemeen ----------
@app.get("/sw.js")
def service_worker():
    """Kleine service worker zodat het kantoor als app op het beginscherm kan (Android/Chrome)."""
    js = "self.addEventListener('install',e=>self.skipWaiting());self.addEventListener('activate',e=>self.clients.claim());" \
         "self.addEventListener('fetch',()=>{});"
    return Response(js, media_type="application/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/")
def home(request: Request, db=Depends(get_db)):
    return go("/kantoor" if current_company(request, db) else "/login")


@app.get("/taal/{code}")
def set_lang(code: str, request: Request, db=Depends(get_db)):
    if code in LANGS:
        request.session["lang"] = code
        c = current_company(request, db)
        if c and not c.is_demo:
            c.lang = code
            db.commit()
        elif c and c.is_demo:
            request.session["demo_lang"] = code
    return go(request.headers.get("referer") or "/")


# ---------- gratis websitecijfer (zonder account) ----------
app.include_router(WG.router)


# ---------- inloggen ----------
@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "login.html")


@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...), db=Depends(get_db)):
    c = db.query(Company).filter(Company.email == email.strip().lower()).first()
    if not c or c.is_demo or not check_pw(password, c.password_hash):
        return render(request, "login.html", error=t("wrong_login", ui_lang(request)), email=email)
    request.session.clear()
    request.session["cid"] = c.id
    return go("/kantoor")


# ---------- Wachtwoord vergeten ----------
def _reset_token(c, uren: int = 2) -> str:
    exp = int(time.time()) + uren * 3600
    sig = hmac.new(SECRET_KEY.encode(), f"{c.id}.{exp}.{c.password_hash[-16:]}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{c.id}.{exp}.{sig}"


def _reset_company(db, token: str):
    try:
        cid, exp, sig = token.split(".")
        c = db.get(Company, int(cid))
        if not c or c.is_demo or int(exp) < time.time():
            return None
        goed = hmac.new(SECRET_KEY.encode(), f"{c.id}.{exp}.{c.password_hash[-16:]}".encode(), hashlib.sha256).hexdigest()[:32]
        return c if hmac.compare_digest(goed, sig) else None
    except Exception:
        return None


def _stuur_reset_mail(c, link: str, lang: str) -> bool:
    if not mail_ready():
        print("Wachtwoord-mail niet verstuurd: mail is niet ingesteld")
        return False
    try:
        import smtplib
        from email.message import EmailMessage
        from email.utils import formataddr
        msg = EmailMessage()
        afzender = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER")
        msg["From"] = formataddr(("Nocturo", afzender))
        msg["To"] = c.email
        msg["Subject"] = K.k("pw_mail_onderwerp", lang)
        msg.set_content(K.k("pw_mail_tekst", lang, naam=c.name, link=link))
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=30) as sm:
            sm.starttls()
            sm.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            sm.send_message(msg)
        return True
    except Exception as ex:
        print("Wachtwoord-mail mislukt:", ex)
        return False


@app.get("/wachtwoord-vergeten", response_class=HTMLResponse)
def pw_vergeten_page(request: Request):
    return render(request, "wachtwoord.html", stap="vraag")


@app.post("/wachtwoord-vergeten", response_class=HTMLResponse)
def pw_vergeten(request: Request, email: str = Form(...), db=Depends(get_db)):
    lang = ui_lang(request)
    c = db.query(Company).filter(Company.email == email.strip().lower()).first()
    gelukt = True
    if c and not c.is_demo:
        link = f"{base_url(request)}/wachtwoord-nieuw?t={_reset_token(c)}"
        gelukt = _stuur_reset_mail(c, link, c.lang or lang)
    # Altijd dezelfde melding, zodat niemand kan uitzoeken welke adressen bij ons bekend zijn.
    return render(request, "wachtwoord.html", stap="verstuurd" if gelukt else "geen_mail")


@app.get("/wachtwoord-nieuw", response_class=HTMLResponse)
def pw_nieuw_page(request: Request, t: str = "", db=Depends(get_db)):
    c = _reset_company(db, t)
    return render(request, "wachtwoord.html", stap="nieuw" if c else "verlopen", token=t)


@app.post("/wachtwoord-nieuw", response_class=HTMLResponse)
def pw_nieuw(request: Request, t: str = Form(...), password: str = Form(...), password2: str = Form(...), db=Depends(get_db)):
    lang = ui_lang(request)
    c = _reset_company(db, t)
    if not c:
        return render(request, "wachtwoord.html", stap="verlopen")
    if len(password) < 8:
        return render(request, "wachtwoord.html", stap="nieuw", token=t, error=K.k("pw_kort", lang))
    if password != password2:
        return render(request, "wachtwoord.html", stap="nieuw", token=t, error=K.k("pw_anders", lang))
    c.password_hash = hash_pw(password)
    db.commit()
    request.session.clear()
    request.session["cid"] = c.id
    flash(request, K.k("pw_klaar", lang))
    return go("/kantoor")


@app.get("/aanmelden", response_class=HTMLResponse)
def register_page(request: Request):
    return render(request, "register.html")


@app.post("/aanmelden")
def register(request: Request, name: str = Form(...), email: str = Form(...), password: str = Form(...),
             country: str = Form(""), lang: str = Form("nl"), db=Depends(get_db)):
    email = email.strip().lower()
    ul = lang if lang in LANGS else ui_lang(request)
    if len(password) < 8:
        return render(request, "register.html", lang=ul, error=t("pw_short", ul), name=name, email=email)
    if db.query(Company).filter(Company.email == email).first():
        return render(request, "register.html", lang=ul, error=t("email_taken", ul), name=name, email=email)
    vat = {"Deutschland": 19.0, "France": 20.0}.get(country, 21.0)
    c = Company(email=email, password_hash=hash_pw(password), name=name.strip(), country=country.strip(),
                lang=ul, default_vat=vat)
    db.add(c)
    db.commit()
    LB.log(f"NIEUW ACCOUNT #{c.id} | {c.name} | {c.email} | land={c.country or '-'} | taal={c.lang}")
    request.session.clear()
    request.session["cid"] = c.id
    return go("/kantoor")


@app.get("/demo")
def demo(request: Request, db=Depends(get_db)):
    c = ensure_demo(db)
    lang = request.session.get("lang") or ui_lang(request)
    request.session.clear()
    request.session["cid"] = c.id
    request.session["demo_lang"] = lang
    return go("/offertes")


@app.get("/uitloggen")
def logout(request: Request):
    lang = request.session.get("lang")
    request.session.clear()
    if lang:
        request.session["lang"] = lang
    return go("/login")


# ---------- het Nocturo-kantoor ----------
def subs_van(db, company) -> dict:
    return {x.app: x for x in db.query(AppSub).filter(AppSub.company_id == company.id).all()}


@app.get("/kantoor/doelgroep", response_class=HTMLResponse)
def doelgroep_kies(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    return render(request, "doelgroep.html", c, lang)


@app.post("/kantoor/doelgroep")
def doelgroep_opslaan(request: Request, doelgroep: str = Form(...), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if doelgroep in K.DOELGROEP_APPS and not c.is_demo:
        c.doelgroep = doelgroep
        db.commit()
    return go("/kantoor")


@app.get("/kantoor", response_class=HTMLResponse)
def kantoor(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if not getattr(c, "doelgroep", "") and not c.is_demo:
        return go("/kantoor/doelgroep")
    subs = subs_van(db, c)
    kaarten = K.kaarten(c, subs)
    zichtbaar = K.DOELGROEP_APPS.get(getattr(c, "doelgroep", "") or "", None)
    if zichtbaar:
        kaarten = [x for x in kaarten if x["key"] in zichtbaar]
    vriend = K.is_vriend(subs)
    cr_actief = bool(K.maat_van(subs))
    for x in kaarten:  # de hele control room of de beheerder: alles staat aan
        if (cr_actief or is_admin_of(c)) and x["key"] != "pling" and x["status"] not in ("actief", "proef"):
            x["status"] = "actief"
    actief = sum(1 for x in kaarten if x["status"] in ("actief", "proef"))
    # Het abonnement rekent met wat echt gehuurd is, niet met wat de beheerder/vriend gratis aan heeft staan.
    beheerder = is_admin_of(c)
    gehuurd = [x for x in K.kaarten(c, subs) if x["status"] == "actief"]
    totaal = 0.0 if (beheerder or vriend) else K.maandbedrag(c, subs)
    cr = subs.get("controlroom")
    from . import snelstart as _SS
    return render(request, "kantoor.html", c, lang, SS_titel=_SS.ui("titel", lang), SS_kaart=_SS.ui("kaart", lang),
                  SS_knop=_SS.ui("kaart_knop", lang), kaarten=kaarten, actief=actief, gehuurd=gehuurd,
                  totaal=totaal, cr=cr, prijs_cr=K.PRIJS_CONTROLROOM, prijs_los=K.PRIJS_LOS,
                  dagen=c.trial_days_left(), vriend=vriend, beheerder=beheerder,
                  maten=K.MATEN, mijn_maat=K.maat_van(subs), maat_wacht=K.maat_aangevraagd(subs))


def _meld_aan_marcel(company, app_key: str):
    """Stuur Marcel een mailtje bij een nieuwe aanvraag (alleen als mail is ingesteld)."""
    LB.log(f"HUURAANVRAAG #{company.id} | {company.name} | {company.email} | app={app_key}")
    if not (mail_ready() and ADMIN_EMAIL):
        return
    try:
        import smtplib
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["From"] = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER")
        msg["To"] = ADMIN_EMAIL
        msg["Reply-To"] = company.email
        naam = {a["key"]: a["name"] for a in K.APPS}.get(app_key) or {
            m["key"]: f"Control Room {m['name']} (€{m['price']:.0f} per maand + btw)" for m in K.MATEN}.get(app_key) or {
            "videoplus": "Video Ads Plus (40 filmpjes)", "extra10": "10 extra filmpjes (eenmalig)"}.get(app_key, "de hele control room")
        msg["Subject"] = f"Nocturo: {company.name} wil {naam} huren"
        msg.set_content(f"{company.name} ({company.email}) heeft in het kantoor gevraagd om {naam}.\n\n"
                        f"Zet het aan via /beheer zodra de betaling binnen is.")
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=30) as sm:
            sm.starttls()
            sm.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            sm.send_message(msg)
    except Exception as ex:  # een mislukte melding mag de klant niet tegenhouden
        print("Melding aan Marcel mislukt:", ex)


@app.post("/kantoor/huur/{app_key}")
def kantoor_huur(app_key: str, request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if app_key not in K.APP_KEYS:
        raise HTTPException(404)
    if c.is_demo:
        return go("/aanmelden")
    sub = db.query(AppSub).filter(AppSub.company_id == c.id, AppSub.app == app_key).first()
    if not sub:
        sub = AppSub(company_id=c.id, app=app_key, status="aangevraagd")
        db.add(sub)
        db.commit()
        _meld_aan_marcel(c, app_key)
    elif sub.status == "uit":
        sub.status = "aangevraagd"
        sub.updated_at = datetime.utcnow()
        db.commit()
        _meld_aan_marcel(c, app_key)
    link = betaallink(app_key, c)
    if link:
        return RedirectResponse(link, status_code=303)
    flash(request, K.k("request_ok", lang))
    return go("/video" if app_key == "videoplus" else "/kantoor")


# ---------- toegang tot de apps ----------
def is_admin_of(c) -> bool:
    return bool(c and ADMIN_EMAIL and c.email == ADMIN_EMAIL)


def heeft_app(db, c, key: str) -> bool:
    if is_admin_of(c):
        return True
    subs = subs_van(db, c)
    if K.maat_van(subs):   # elke maat (en een vriend) heeft alle afdelingen
        return True
    return bool(subs.get(key) and subs[key].status == "actief")


def _video_proef(company_id: int) -> bool:
    """Proeffilmpjes krijgen een watermerk; wie Video Ads heeft (betaald, vriend of beheerder) niet."""
    try:
        with SessionLocal() as db:
            c = db.get(Company, company_id)
            return bool(c) and not heeft_app(db, c, "video")
    except Exception as ex:
        print("watermerk-check mislukt:", ex)
        return False


VA.is_proef = _video_proef


def maat_van(db, c):
    """De maat (Basis/Plus/Pro) van deze klant, of None. De beheerder en vrienden krijgen Pro."""
    return K.maat_van(subs_van(db, c), gratis=is_admin_of(c))


def _filmpjes(db, c):
    m = maat_van(db, c)
    return m["filmpjes"] if m else None


def video_plus(db, c) -> bool:
    subs = subs_van(db, c)
    return bool(subs.get("videoplus") and subs["videoplus"].status == "actief")


# Betaallinks (Stripe Payment Links van TagPoint). Leeg = nog niet ingesteld, dan blijft het een aanvraag.
STRIPE_LINKS = {
    "search": "STRIPE_LINK_APP", "offerte": "STRIPE_LINK_APP", "pling": "STRIPE_LINK_APP",
    "video": "STRIPE_LINK_VIDEO", "videoplus": "STRIPE_LINK_PLUS",
    "controlroom": "STRIPE_LINK_CONTROLROOM", "extra10": "STRIPE_LINK_EXTRA10",
    "basis": "STRIPE_LINK_CR_BASIS", "plus": "STRIPE_LINK_CR_PLUS", "pro": "STRIPE_LINK_CR_PRO",
}


def betaallink(key: str, c) -> str:
    from urllib.parse import urlencode
    url = (os.environ.get(STRIPE_LINKS.get(key, ""), "") or "").strip()
    if not url:
        return ""
    return url + ("&" if "?" in url else "?") + urlencode({"prefilled_email": c.email or "",
                                                            "client_reference_id": f"nocturo-{c.id}-{key}"})


# ---------- Stripe: na betalen gaat het abonnement vanzelf aan ----------
# Robin zet in Stripe een webhook naar /stripe/webhook en geeft ons de geheime code (whsec_...).
# Die staat op Render als STRIPE_WEBHOOK_SECRET. Zonder die code doet de brievenbus niets.

def _stripe_echt(payload: bytes, kop: str, geheim: str, tolerantie: int = 300) -> bool:
    """Klopt de handtekening van Stripe? (zelfde controle als de officiële Stripe-bibliotheek)"""
    delen = dict()
    v1 = []
    for stuk in (kop or "").split(","):
        k, _, v = stuk.strip().partition("=")
        if k == "v1":
            v1.append(v)
        elif k:
            delen[k] = v
    try:
        t = int(delen.get("t", ""))
    except ValueError:
        return False
    if abs(time.time() - t) > tolerantie:
        return False
    verwacht = hmac.new(geheim.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(verwacht, x) for x in v1)


def _zet_app(db, company_id: int, key: str, status: str):
    sub = db.query(AppSub).filter(AppSub.company_id == company_id, AppSub.app == key).first()
    if not sub:
        sub = AppSub(company_id=company_id, app=key)
        db.add(sub)
    sub.status = status
    sub.updated_at = datetime.utcnow()


def _meld_betaling(company, onderwerp: str, tekst: str):
    """Kort mailtje aan Marcel als er iets met een betaling gebeurt (alleen als mail is ingesteld)."""
    LB.log(f"BETALING {onderwerp}" + (f" | #{company.id} {company.email}" if company is not None else ""))
    if not (mail_ready() and ADMIN_EMAIL):
        return
    try:
        import smtplib
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["From"] = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER")
        msg["To"] = ADMIN_EMAIL
        if company is not None and company.email:
            msg["Reply-To"] = company.email
        msg["Subject"] = onderwerp
        msg.set_content(tekst)
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=30) as sm:
            sm.starttls()
            sm.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            sm.send_message(msg)
    except Exception as ex:
        print("Betaalmelding aan Marcel mislukt:", ex)


def _naam_van(key: str) -> str:
    return {m["key"]: f"Control Room {m['name']}" for m in K.MATEN}.get(key) or {
        a["key"]: a["name"] for a in K.APPS}.get(key) or {
        "videoplus": "Video Ads Plus", "extra10": "10 extra filmpjes", "controlroom": "Control Room"}.get(key, key)


@app.post("/stripe/webhook")
async def stripe_webhook(request: Request, db=Depends(get_db)):
    geheim = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()
    if not geheim:
        raise HTTPException(503, "Stripe is nog niet gekoppeld")
    payload = await request.body()
    if not _stripe_echt(payload, request.headers.get("stripe-signature", ""), geheim):
        raise HTTPException(400, "Ongeldige handtekening")
    ev = json.loads(payload)
    ev_id, soort = ev.get("id", ""), ev.get("type", "")
    obj = (ev.get("data") or {}).get("object") or {}
    if not ev_id or db.get(StripeEvent, ev_id):
        return JSONResponse({"ok": True, "dubbel": True})

    if soort == "checkout.session.completed":
        ref = obj.get("client_reference_id") or ""
        delen = ref.split("-", 2)
        if len(delen) == 3 and delen[0] == "nocturo" and delen[1].isdigit():
            cid, key = int(delen[1]), delen[2]
            c = db.get(Company, cid)
            if c and (key in K.APP_KEYS or key == "extra10"):
                if key == "extra10":
                    db.add(VideoExtra(company_id=c.id, maand=datetime.utcnow().strftime("%Y-%m"), aantal=10))
                else:
                    if key in K.MAAT_KEYS:   # overstappen: de andere maten gaan uit
                        for m in K.MAAT_KEYS:
                            if m != key:
                                x = db.query(AppSub).filter(AppSub.company_id == c.id, AppSub.app == m).first()
                                if x and x.status != "uit":
                                    x.status = "uit"
                                    x.updated_at = datetime.utcnow()
                    _zet_app(db, c.id, key, "actief")
                    sid = obj.get("subscription")
                    if sid and not db.get(StripeSub, sid):
                        db.add(StripeSub(stripe_id=sid, company_id=c.id, app=key))
                db.add(StripeEvent(event_id=ev_id))
                db.commit()
                _meld_betaling(c, f"Nocturo: {c.name} heeft betaald voor {_naam_van(key)}",
                               f"{c.name} ({c.email}) heeft via Stripe betaald voor {_naam_van(key)}.\n\n"
                               f"Het kantoor heeft het zelf aangezet. Je hoeft niets te doen.")
                return JSONResponse({"ok": True})
        # betaling zonder herkenbare klant: wel melden, dan kijkt Marcel het na
        db.add(StripeEvent(event_id=ev_id))
        db.commit()
        _meld_betaling(None, "Nocturo: betaling zonder herkenbare klant",
                       f"Stripe meldt een betaling ({obj.get('customer_details', {}).get('email', 'onbekend')}), "
                       f"maar het kantoor weet niet bij welk account die hoort. Even nakijken in Stripe.")
        return JSONResponse({"ok": True})

    if soort == "customer.subscription.deleted":
        link = db.get(StripeSub, obj.get("id", ""))
        if link:
            _zet_app(db, link.company_id, link.app, "uit")
            c = db.get(Company, link.company_id)
            db.add(StripeEvent(event_id=ev_id))
            db.commit()
            if c:
                _meld_betaling(c, f"Nocturo: {c.name} heeft {_naam_van(link.app)} opgezegd",
                               f"Het abonnement {_naam_van(link.app)} van {c.name} ({c.email}) is gestopt. "
                               f"Het kantoor heeft het zelf uitgezet.")
            return JSONResponse({"ok": True})

    if soort == "invoice.payment_failed":
        link = db.get(StripeSub, obj.get("subscription") or "")
        c = db.get(Company, link.company_id) if link else None
        db.add(StripeEvent(event_id=ev_id))
        db.commit()
        _meld_betaling(c, "Nocturo: een betaling is mislukt",
                       f"Stripe kon een maandbetaling niet afschrijven"
                       f"{' bij ' + c.name + ' (' + c.email + ')' if c else ''}. "
                       f"Stripe probeert het zelf nog een paar keer; lukt het niet, dan stopt het abonnement vanzelf.")
        return JSONResponse({"ok": True})

    db.add(StripeEvent(event_id=ev_id))
    db.commit()
    return JSONResponse({"ok": True})


@app.get("/media/{token}")
def media(token: str, request: Request, db=Depends(get_db)):
    # Alleen het gevraagde stukje uit de database halen, nooit het hele filmpje in het geheugen:
    # een iPad vraagt een filmpje in veel stukjes tegelijk op, en het geheugen van de server is klein.
    from sqlalchemy import func as _f
    rij = db.query(Media.id, Media.mime, _f.length(Media.data)).filter(Media.token == token).first()
    if not rij:
        raise HTTPException(404)
    mid, mime, lengte = rij
    kop = {"Cache-Control": "public, max-age=31536000", "Accept-Ranges": "bytes"}
    start, eind, deel = 0, lengte - 1, False
    bereik = request.headers.get("range", "")
    if bereik.startswith("bytes="):
        try:
            a, _, b = bereik[6:].split(",")[0].partition("-")
            start = int(a) if a else max(0, lengte - int(b))
            eind = min(int(b) if (a and b) else lengte - 1, lengte - 1, start + 2 * 1024 * 1024 - 1)
            deel = True
        except ValueError:
            start, eind = 0, lengte - 1
    if start >= lengte:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{lengte}"})
    stuk = db.query(_f.substr(Media.data, start + 1, eind - start + 1)).filter(Media.id == mid).scalar() or b""
    if deel:
        kop["Content-Range"] = f"bytes {start}-{start + len(stuk) - 1}/{lengte}"
        return Response(bytes(stuk), status_code=206, media_type=mime, headers=kop)
    return Response(bytes(stuk), media_type=mime, headers=kop)


# ---------- Video Ads ----------
def _zaal_info(db, videos, lang):
    """Wachtscherm: robotfilmpjes plus wat de robots op dit moment écht voor je doen."""
    from . import zaal as ZA
    v = next((x for x in videos if x.status in ("pending", "processing")), None)
    if not v:
        return None
    zeg = []
    zeg.append(("search", K.k("zl_speurder", lang, t=v.title)))
    if v.voiceover:
        zeg.append(("check", K.k("zl_tekst", lang, t=(v.voiceover[:110] + ("…" if len(v.voiceover) > 110 else "")))))
    if getattr(v, "echt", False) and v.voiceover and not v.render_id:
        zeg.append(("video", K.k("zl_beweeg", lang)))
    if v.render_id:
        zeg.append(("video", K.k("zl_monteer", lang)))
        zeg.append(("pling", K.k("zl_bijna", lang)))
    return {"clips": ZA.speel(db), "zeg": zeg}


@app.get("/snelstart", response_class=HTMLResponse)
@app.get("/snelstart/{n}", response_class=HTMLResponse)
def snelstart(request: Request, n: int = 0, db=Depends(get_db)):
    """Korte cursus "Verkopen met je kantoor": 5 lessen, elk met een opdracht in het kantoor."""
    from . import snelstart as SS
    c, lang = company_ctx(request, db)
    lessen = SS.lessen(lang)
    les = lessen[n - 1] if 1 <= n <= len(lessen) else None
    return render(request, "snelstart.html", c, lang, lessen=lessen, les=les, n=n, slot=n > len(lessen),
                  S=lambda k: SS.ui(k, lang), opmaak=SS.opmaak, cursus_url=SS.CURSUS_URL)


@app.get("/video", response_class=HTMLResponse)
def video_page(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    actief = heeft_app(db, c, "video")
    videos = db.query(Video).filter(Video.company_id == c.id).order_by(Video.created_at.desc()).limit(60).all()
    VA.ververs(db, videos)
    over, limiet = VA.tegoed(db, c.id, actief, video_plus(db, c), _filmpjes(db, c))
    bezig = any(v.status in ("pending", "processing") for v in videos)
    qp = request.query_params
    # stond de klant op het filmpje te wachten en is het nu klaar: meteen door naar Plaatsen
    wacht = qp.get("wacht", "")
    if wacht.isdigit():
        w = next((x for x in videos if x.id == int(wacht)), None)
        if w and w.status == "completed":
            return go(f"/video/{w.id}/plaatsen")
    bezig_id = next((x.id for x in videos if x.status in ("pending", "processing")), "")
    # de keuzes van het vorige filmpje blijven staan, dan hoeft de klant niets opnieuw in te stellen
    vorig = videos[0] if videos else None
    vorige_naam = (vorig.winkel or "") if vorig else ""
    if vorige_naam == (c.name or ""):
        # dat was onze eigen invulling (naam leeg gelaten -> accountnaam); niet als "ingevuld" laten staan,
        # anders komt er de volgende keer stilletjes de accountnaam onderaan i.p.v. de website
        vorige_naam = ""
    vooraf = {"titel": qp.get("titel", "")[:120], "omschrijving": qp.get("omschrijving", "")[:2000],
              "winkel": qp.get("winkel", "")[:255] or vorige_naam,
              "site": qp.get("site", "")[:255] or ((vorig.site or "") if vorig else "") or (c.website or ""),
              "taal": qp.get("taal", "") if qp.get("taal", "") in ("nl", "en", "de", "fr", "es") else ((vorig.lang or "") if vorig else "")}
    keus = {"stijl": (getattr(vorig, "stijl", "") or "foto") if vorig else "foto",
            "stem": (getattr(vorig, "stem", "") or "") if vorig else "",
            "muziek": (getattr(vorig, "muziek", "") or "") if vorig else "",
            "onderaan": (getattr(vorig, "onderaan", "") or "").replace("auto-site", "") if vorig else ""}
    eigen = db.query(EigenStem.created_at).filter(EigenStem.company_id == c.id).first() if VA.eigen_stem_aan() else None
    if keus["stem"] == VA.EIGEN and not eigen:
        keus["stem"] = ""
    return render(request, "video.html", c, lang, videos=videos, actief=actief, over=over, limiet=limiet, vooraf=vooraf, keus=keus, muziek=VA.MUZIEK, stijlen=VA.stijlen(),
                  eigen_aan=VA.eigen_stem_aan(), eigen_sinds=(date_str(eigen[0], lang) if eigen else ""),
                  bezig=bezig, bezig_id=bezig_id, va_klaar=VA.klaar(), plus=video_plus(db, c), echt_kost=VA.ECHT_KOST,
                  zaal=_zaal_info(db, videos, lang) if bezig else None,
                  plus_aangevraagd=bool(subs_van(db, c).get("videoplus") and subs_van(db, c)["videoplus"].status == "aangevraagd"))


@app.post("/video/nieuw")
async def video_nieuw(request: Request, title: str = Form(...), price: str = Form("0"), description: str = Form(""),
                      vlang: str = Form("nl"), stijl: str = Form("foto"), muziek: str = Form(""), stem: str = Form(""), winkel: str = Form(""), site: str = Form(""), onderaan: str = Form(""), soort: str = Form("gewoon"), beweging: str = Form(""), eigen_tekst: str = Form(""), slotzin: str = Form(""), regels: str = Form(""), knop: str = Form(""), fotos: list[UploadFile] = File(default=[]),
                      clip: UploadFile | None = File(None), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if c.is_demo:
        return go("/aanmelden")
    actief = heeft_app(db, c, "video")
    over, _ = VA.tegoed(db, c.id, actief, video_plus(db, c), _filmpjes(db, c))
    if over <= 0:
        flash(request, K.k("v_limit" if actief else "v_trial_over", lang), "fout")
        return go("/video")
    echt = soort == "echt"
    if echt and over < VA.ECHT_KOST:
        flash(request, K.k("v_echt_te_weinig", lang, n=VA.ECHT_KOST), "fout")
        return go("/video")
    if not VA.klaar():
        flash(request, K.k("v_not_ready", lang), "fout")
        return go("/video")
    # eigen filmpje (mag ook): bewaren als tijdelijk bestand, de achtergrondtaak maakt het klein
    clip_pad = ""
    if clip is not None and clip.filename:
        mime = (clip.content_type or "").lower()
        clip.file.seek(0, 2)
        grootte = clip.file.tell()
        clip.file.seek(0)
        if not (mime.startswith("video/") or clip.filename.lower().endswith((".mp4", ".mov", ".m4v"))) or not grootte:
            flash(request, K.k("v_clip_fout", lang), "fout")
            return go("/video")
        if grootte > 300 * 1024 * 1024:
            flash(request, K.k("v_clip_groot", lang), "fout")
            return go("/video")
        if echt:
            flash(request, K.k("v_clip_echt", lang), "fout")
            return go("/video")
        import shutil
        import uuid
        os.makedirs(VA.CLIP_MAP, exist_ok=True)
        ext = os.path.splitext(clip.filename)[1].lower()[:5] or ".mov"
        clip_pad = os.path.join(VA.CLIP_MAP, f"upload-{uuid.uuid4().hex}{ext}")
        with open(clip_pad, "wb") as uit:
            shutil.copyfileobj(clip.file, uit, 1024 * 1024)
    tokens = []
    for f in (fotos or [])[:(VA.CLIP_FOTOS if clip_pad else 4)]:
        if not f or not f.filename:
            continue
        data = await f.read()
        mime = (f.content_type or "").lower()
        if not mime.startswith("image/") or not data or len(data) > 8 * 1024 * 1024:
            continue
        m = Media(company_id=c.id, mime=mime, data=data)
        db.add(m)
        db.flush()
        tokens.append(m.token)
    if not tokens and not clip_pad and not (site.strip() or c.website or "").strip():
        # geen foto's en ook geen website om ze vandaan te halen
        db.rollback()
        flash(request, K.k("v_need_photo", lang), "fout")
        return go("/video")
    try:
        prijs = float(price.replace(",", ".") or 0)
    except ValueError:
        prijs = 0.0
    v = Video(company_id=c.id, title=title.strip()[:255], price=prijs, description=description.strip()[:2000],
              lang=vlang if vlang in LANGS else lang, media_tokens=",".join(tokens),
              stijl=stijl if stijl in VA.stijlen() else VA.STANDAARD_STIJL,
              eigen_tekst=eigen_tekst.strip()[:VA.EIGEN_TEKST_MAX], slot=VA.slot_json(slotzin, regels.splitlines(), knop),
              muziek=muziek if muziek in VA.MUZIEK_KEYS else "",
              stem=(stem if stem in VA.STEMMEN else
                    VA.EIGEN if (stem == VA.EIGEN and VA.eigen_stem_aan()
                                 and db.query(EigenStem.id).filter(EigenStem.company_id == c.id).first()) else ""),
              echt=echt, beweging=(beweging.strip()[:600] if echt else ""),
              winkel=(winkel.strip() or c.name)[:255], site=(site.strip() or c.website or "")[:255],
              # naam leeg gelaten maar website wel ingevuld: dan altijd de website onderaan (zoals de hint belooft),
              # ook als "naam" nog van het vorige filmpje aan stond
              onderaan=("auto-site" if onderaan != "site" and not winkel.strip() and site.strip()
                        else onderaan if onderaan in ("naam", "site") else ""),
              clip=clip_pad)
    db.add(v)
    db.commit()
    VA.start_op_achtergrond(v.id, base_url(request), v.winkel, v.site)
    flash(request, K.k("v_started_echt" if echt else "v_started", lang))
    return go("/video")



@app.post("/video/eigenstem")
async def eigen_stem_opslaan(request: Request, toestemming: str = Form(""), opname: UploadFile | None = File(None),
                             db=Depends(get_db)):
    """Eigen stem: één opname per bedrijf, alleen met toestemming van de spreker (13 dec 2026)."""
    c, lang = company_ctx(request, db)
    if c.is_demo:
        return go("/aanmelden")
    if not VA.eigen_stem_aan():
        return go("/video")
    if toestemming != "ja":
        flash(request, K.k("es_toestemming_nodig", lang), "fout")
        return go("/video#eigenstem")
    if opname is None or not opname.filename:
        flash(request, K.k("es_geen_bestand", lang), "fout")
        return go("/video#eigenstem")
    data = await opname.read()
    naam = opname.filename.lower()
    mime = (opname.content_type or "").lower()
    if not mime.startswith("audio/") and mime not in ("video/mp4", "video/quicktime"):
        mime = ("audio/mp4" if naam.endswith((".m4a", ".mp4")) else "audio/wav" if naam.endswith(".wav")
                else "audio/mpeg" if naam.endswith(".mp3") else "")
    if not mime:
        flash(request, K.k("es_geen_geluid", lang), "fout")
        return go("/video#eigenstem")
    if len(data) > VA.EIGEN_MAX:
        flash(request, K.k("es_te_groot", lang), "fout")
        return go("/video#eigenstem")
    if len(data) < VA.EIGEN_MIN:
        flash(request, K.k("es_te_kort", lang), "fout")
        return go("/video#eigenstem")
    rij = db.query(EigenStem).filter(EigenStem.company_id == c.id).first()
    oude_kloon = rij.kloon_naam if rij else None
    if not rij:
        rij = EigenStem(company_id=c.id, data=data)
        db.add(rij)
    rij.data, rij.mime, rij.created_at = data, mime, datetime.utcnow()
    rij.kloon_naam, rij.kloon_gebruikt = None, None   # nieuwe opname = nieuwe kloon
    rij.toestemming = K.k("es_toestemming", lang)   # de precieze tekst waar de klant ja op zei
    db.commit()
    VA.verwijder_klonen([oude_kloon])                 # de oude kloon hoort bij de oude opname
    flash(request, K.k("es_opgeslagen", lang))
    return go("/video#eigenstem")


@app.post("/video/eigenstem/weg")
def eigen_stem_weg(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if c.is_demo:
        return go("/aanmelden")
    rij = db.query(EigenStem).filter(EigenStem.company_id == c.id).first()
    oude_kloon = rij.kloon_naam if rij else None
    db.query(EigenStem).filter(EigenStem.company_id == c.id).delete()
    db.commit()
    VA.verwijder_klonen([oude_kloon])
    flash(request, K.k("es_verwijderd", lang))
    return go("/video#eigenstem")


@app.get("/stemopname/{stuk}")
def stemopname(stuk: str, db=Depends(get_db)):
    """De opname, alleen voor de montagemachine via een ondertekende link van 30 minuten."""
    cid = VA.stemopname_bedrijf(stuk)
    rij = db.query(EigenStem).filter(EigenStem.company_id == cid).first() if cid else None
    if not rij:
        raise HTTPException(404)
    return Response(bytes(rij.data), media_type=rij.mime, headers={"Cache-Control": "no-store"})


@app.post("/video/extra")
def video_extra(request: Request, db=Depends(get_db)):
    """10 extra filmpjes bijkopen: naar de betaallink, en Marcel krijgt een seintje."""
    c, lang = company_ctx(request, db)
    if c.is_demo:
        return go("/aanmelden")
    _meld_aan_marcel(c, "extra10")
    link = betaallink("extra10", c)
    if link:
        return RedirectResponse(link, status_code=303)
    flash(request, K.k("request_ok", lang))
    return go("/video")


@app.post("/montage/klaar")
async def montage_klaar(request: Request, db=Depends(get_db)):
    """De eigen montagemachine (Render Workflow) stuurt hier de klare film of de fout terug."""
    form = await request.form()
    job_id = str(form.get("jobId") or "")
    sha = request.headers.get("x-montage-sha256", "")
    secret = os.environ.get("MONTAGE_SECRET", "")
    verwacht = hmac.new(secret.encode(), f"{job_id}:{sha}".encode(), hashlib.sha256).hexdigest()
    if not secret or not job_id or not hmac.compare_digest(verwacht, request.headers.get("x-montage-signature", "")):
        raise HTTPException(status_code=403)
    v = db.query(Video).filter(Video.render_id == "m:" + job_id).first()
    if not v:
        return JSONResponse({"ok": False, "reden": "onbekend filmpje"}, status_code=404)
    film = form.get("film")
    if film is None or not hasattr(film, "read"):
        v.status, v.error = "failed", ("Montage mislukt: " + str(form.get("error") or ""))[:500]
        db.commit()
        return JSONResponse({"ok": True})
    data = await film.read()
    if hashlib.sha256(data).hexdigest() != sha:
        raise HTTPException(status_code=400)
    VA.montage_klaar(db, v, data, base_url(request))
    print(f"Video {v.id}: film van de montagemachine ontvangen ({len(data)} bytes)")
    return JSONResponse({"ok": True})


@app.get("/video/{vid}/download")
def video_download(vid: int, request: Request, db=Depends(get_db)):
    """Het filmpje als bestand downloaden (de CDN-link opent alleen in de browser)."""
    import re
    import requests as rq
    from fastapi.responses import StreamingResponse
    c, lang = company_ctx(request, db)
    v = db.get(Video, vid)
    if not v or v.company_id != c.id or v.status != "completed" or not v.url:
        return go("/video")
    r = rq.get(v.url, stream=True, timeout=60)
    if r.status_code != 200:
        return go(v.url)
    naam = re.sub(r"[^A-Za-z0-9_-]+", "-", (v.title or "filmpje")).strip("-")[:60] or "filmpje"
    headers = {"Content-Disposition": f'attachment; filename="{naam}.mp4"'}
    if r.headers.get("Content-Length"):
        headers["Content-Length"] = r.headers["Content-Length"]
    return StreamingResponse(r.iter_content(64 * 1024), media_type="video/mp4", headers=headers)

@app.get("/video/{vid}/plaatsen", response_class=HTMLResponse)
def video_plaatsen(vid: int, request: Request, db=Depends(get_db)):
    """Zelf plaatsen: per kanaal een kant-en-klare tekst, het filmpje delen en de app openen."""
    from urllib.parse import quote
    from . import plaatsen as PL
    from .verbruik import voor
    c, lang = company_ctx(request, db)
    v = db.get(Video, vid)
    if not v or v.company_id != c.id or v.status != "completed":
        return go("/video")
    voor(c.id, "plaatsteksten")
    try:
        teksten = PL.teksten_van(v, v.winkel or c.name, v.site or c.website or "", db)
    except Exception as ex:
        print(f"Video {v.id}: plaatsteksten mislukt:", ex)
        flash(request, K.k("pl_fout", lang), "fout")
        return go("/video")
    kanalen = [{"key": k, "naam": PL.NAAM[k], "tekst": teksten[k], "filmpje": k in PL.MET_FILMPJE,
                "open": PL.OPEN[k].format(tekst=quote(teksten[k]))} for k in PL.KANALEN]
    return render(request, "plaatsen.html", c, lang, v=v, kanalen=kanalen)


@app.post("/video/{vid}/opnieuw")
def video_opnieuw(vid: int, request: Request, db=Depends(get_db)):
    """Een mislukt filmpje met hetzelfde product en dezelfde foto's opnieuw laten maken."""
    c, lang = company_ctx(request, db)
    if c.is_demo:
        return go("/aanmelden")
    v = db.get(Video, vid)
    if not v or v.company_id != c.id or v.status != "failed":
        return go("/video")
    actief = heeft_app(db, c, "video")
    over, _ = VA.tegoed(db, c.id, actief, video_plus(db, c), _filmpjes(db, c))
    if over < (VA.ECHT_KOST if v.echt else 1):
        flash(request, K.k("v_limit" if actief else "v_trial_over", lang), "fout")
        return go("/video")
    if not VA.klaar():
        flash(request, K.k("v_not_ready", lang), "fout")
        return go("/video")
    v.status, v.error, v.render_id, v.voiceover, v.url, v.thumb, v.kling = "pending", "", "", "", "", "", ""
    db.commit()
    VA.start_op_achtergrond(v.id, base_url(request), v.winkel or c.name, v.site or c.website or "")
    flash(request, K.k("v_started", lang))
    return go("/video")



@app.get("/vragen", response_class=HTMLResponse)
def vragen_page(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    return render(request, "vragen.html", c, lang, vragen=vragen_in(lang), hl=handleiding_in(lang))

# ---------- Website-check & verkoopplan (hoort bij Video Ads) ----------
def check_tegoed(db, c) -> tuple[int, int]:
    actief = heeft_app(db, c, "video")
    q = db.query(WebsiteCheck).filter(WebsiteCheck.company_id == c.id, WebsiteCheck.status != "failed")
    if actief:
        nu = datetime.utcnow()
        n = q.filter(WebsiteCheck.created_at >= datetime(nu.year, nu.month, 1)).count()
        m = maat_van(db, c)
        per = m["checks"] if m else WC.PER_MAAND
        return max(0, per - n), per
    return max(0, WC.PROEF - q.count()), WC.PROEF


def _vastgelopen_checks_opruimen(db, company_id: int):
    """Een check die na 5 minuten nog loopt, is afgebroken (bijv. door een herstart van de server)."""
    grens = datetime.utcnow() - timedelta(minutes=5)
    oud = db.query(WebsiteCheck).filter(WebsiteCheck.company_id == company_id,
                                       WebsiteCheck.status.in_(["pending", "processing"]),
                                       WebsiteCheck.created_at < grens).all()
    for x in oud:
        x.status, x.error = "failed", "afgebroken"
    if oud:
        db.commit()


@app.get("/check/status")
def check_status(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    _vastgelopen_checks_opruimen(db, c.id)
    bezig = db.query(WebsiteCheck).filter(WebsiteCheck.company_id == c.id,
                                          WebsiteCheck.status.in_(["pending", "processing"])).count()
    return JSONResponse({"bezig": bool(bezig)})


@app.get("/check", response_class=HTMLResponse)
def check_page(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    _vastgelopen_checks_opruimen(db, c.id)
    checks = db.query(WebsiteCheck).filter(WebsiteCheck.company_id == c.id).order_by(WebsiteCheck.created_at.desc()).limit(10).all()
    laatste = next((x for x in checks if x.status == "done"), None)
    rapport = json.loads(laatste.result_json) if laatste and laatste.result_json else None
    bezig = any(x.status in ("pending", "processing") for x in checks)
    over, limiet = check_tegoed(db, c)
    return render(request, "check.html", c, lang, checks=checks, laatste=laatste, rapport=rapport, bezig=bezig,
                  over=over, limiet=limiet, video_actief=heeft_app(db, c, "video"))


@app.post("/check/nieuw")
def check_nieuw(request: Request, url: str = Form(...), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if c.is_demo:
        return go("/aanmelden")
    over, _ = check_tegoed(db, c)
    if over <= 0:
        flash(request, K.k("wc_op", lang), "fout")
        return go("/check")
    url = url.strip()[:500]
    if not url:
        return go("/check")
    if not c.website:
        c.website = url
    x = WebsiteCheck(company_id=c.id, url=url)
    db.add(x)
    db.commit()
    WC.start_op_achtergrond(x.id, c.name, lang)
    flash(request, K.k("wc_gestart", lang))
    return go("/check")

# ---------- Search & Analyze ----------
def sa_profiel(db, c) -> SAProfiel:
    p = db.query(SAProfiel).filter(SAProfiel.company_id == c.id).first()
    if not p:
        p = SAProfiel(company_id=c.id, afzender=c.name, link=c.website or "", smtp_user=c.email,
                      landen="NL,BE" if (c.lang or "nl") == "nl" else "UK,US")
        db.add(p)
        db.commit()
    return p


@app.get("/search", response_class=HTMLResponse)
def search_page(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if not heeft_app(db, c, "search"):
        flash(request, K.k("no_access", lang), "fout")
        return go("/kantoor")
    p = sa_profiel(db, c)
    leads = db.query(SALead).filter(SALead.company_id == c.id).order_by(SALead.created_at.desc()).limit(100).all()
    totaal = db.query(SALead).filter(SALead.company_id == c.id, SALead.status == "verstuurd").count()
    return render(request, "search.html", c, lang, p=p, leads=leads, totaal=totaal, alle_landen=SA.LANDEN,
                  gekozen=set((p.landen or "").split(",")), bezig=SA.bezig(c.id), heeft_ww=bool(p.smtp_pass) or (is_admin_of(c) and bool(SA.server_mail())))


@app.post("/search/instellingen")
async def search_save(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if not heeft_app(db, c, "search") or c.is_demo:
        return go("/kantoor")
    form = await request.form()
    p = sa_profiel(db, c)
    p.aanbod = (form.get("aanbod") or "").strip()[:3000]
    p.link = (form.get("link") or "").strip()[:255]
    p.afzender = (form.get("afzender") or "").strip()[:255]
    p.smtp_user = (form.get("smtp_user") or "").strip()[:255]
    if (form.get("smtp_pass") or "").strip():
        p.smtp_pass = SA.versleutel(form.get("smtp_pass").strip())
    p.smtp_server = (form.get("smtp_server") or "smtp.gmail.com").strip()[:255]
    try:
        p.smtp_port = int(form.get("smtp_port") or 465)
    except ValueError:
        p.smtp_port = 465
    p.landen = ",".join(x for x in form.getlist("landen") if x in SA.LANDEN) or "NL,BE"
    p.niche = (form.get("niche") or "").strip()[:255]
    m = maat_van(db, c)
    hoogst = m["mails"] if m else 10
    try:
        p.per_dag = max(1, min(hoogst, int(form.get("per_dag") or hoogst)))
    except ValueError:
        p.per_dag = hoogst
    p.aan = form.get("aan") == "1"
    db.commit()
    flash(request, K.k("s_saved", lang))
    return go("/search")


@app.post("/search/test")
def search_test(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if not heeft_app(db, c, "search"):
        return go("/kantoor")
    p = sa_profiel(db, c)
    if not p.smtp_user or not p.smtp_pass:
        flash(request, K.k("s_incomplete", lang), "fout")
        return go("/search")
    ok, melding = SA.testmail(p)
    flash(request, K.k("s_test_ok", lang) if ok else K.k("s_test_fail", lang, m=str(melding)[:150]), "ok" if ok else "fout")
    return go("/search")


@app.post("/search/ronde")
def search_run(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if not heeft_app(db, c, "search"):
        return go("/kantoor")
    p = sa_profiel(db, c)
    if not (p.aanbod and p.smtp_user and (p.smtp_pass or (is_admin_of(c) and SA.server_mail()))):
        flash(request, K.k("s_incomplete", lang), "fout")
        return go("/search")
    SA.ronde_op_achtergrond(c.id)
    flash(request, K.k("s_running", lang))
    return go("/search")


# ---------- dagelijkse ronde (wordt elke werkdag aangeroepen door GitHub Actions) ----------
@app.api_route("/cron/dagelijks", methods=["GET", "POST"])
def cron_dagelijks(db=Depends(get_db)):
    actief = set()
    for x in db.query(Company).filter(Company.is_active == True, Company.is_demo == False).all():  # noqa: E712
        if heeft_app(db, x, "search"):
            actief.add(x.id)
            # nooit meer mails per dag dan de maat toestaat (ook na overstappen naar een kleinere maat)
            m = maat_van(db, x)
            p = db.query(SAProfiel).filter(SAProfiel.company_id == x.id).first()
            if m and p and (p.per_dag or 0) > m["mails"]:
                p.per_dag = m["mails"]
                db.commit()
    return {"gestart": SA.dagelijkse_ronde(actief)}


@app.get("/cron/status")
def cron_status():
    return {"bezig": len(SA._BEZIG)}


def company_ctx(request: Request, db):
    c = need_company(request, db)
    lang = request.session.get("demo_lang") if c.is_demo else c.lang
    return c, (lang if lang in LANGS else "nl")


# ---------- offertes ----------
@app.get("/offertes", response_class=HTMLResponse)
def quotes_list(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    quotes = db.query(Quote).filter(Quote.company_id == c.id).order_by(Quote.created_at.desc()).all()
    rows, open_n, open_value, acc_n, acc_value, decided, won = [], 0, 0.0, 0, 0.0, 0, 0
    month_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for q in quotes:
        tot = totals(lines_of(q))
        rows.append((q, tot))
        if q.status in ("concept", "verstuurd"):
            open_n += 1
            open_value += tot["total"]
        if q.status in ("akkoord", "afgewezen"):
            decided += 1
            if q.status == "akkoord":
                won += 1
        if q.status == "akkoord" and q.decided_at and q.decided_at >= month_start:
            acc_n += 1
            acc_value += tot["total"]
    stats = {"open_n": open_n, "open_value": open_value, "acc_n": acc_n, "acc_value": acc_value,
             "rate": round(100 * won / decided) if decided else None}
    return render(request, "quotes.html", c, lang, rows=rows, stats=stats)


@app.get("/nieuw", response_class=HTMLResponse)
def new_page(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    n_products = db.query(Product).filter(Product.company_id == c.id).count()
    return render(request, "new.html", c, lang, n_products=n_products, qlang=lang)


@app.post("/nieuw")
def new_quote(request: Request, wish: str = Form(...), qlang: str = Form("nl"), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    via_js = request.headers.get("x-nocturo") == "1"  # wachtscherm wacht zelf op het antwoord

    def fout(msg, url=None):
        if via_js:
            return JSONResponse({"error": msg, "url": url})
        if url:
            flash(request, msg, "fout")
            return go(url)
        n_products = db.query(Product).filter(Product.company_id == c.id).count()
        return render(request, "new.html", c, lang, n_products=n_products, qlang=qlang, wish=wish, error=msg)

    if not c.access_ok():
        return fout(t("trial_over", lang), "/offertes")
    wish = (wish or "").strip()[:8000]
    if not wish:
        return fout(t("what_wants", lang))
    qlang = qlang if qlang in LANGS else lang
    ip = request.client.host if request.client else "?"
    if not ai_allowed(f"demo:{ip}" if c.is_demo else f"c:{c.id}", 8 if c.is_demo else 120):
        return fout(t("ai_error", lang) + " (limit)")
    products = db.query(Product).filter(Product.company_id == c.id).order_by(Product.name).all()
    try:
        data = ai.make_quote(c, products, wish, qlang)
    except ai.AIError as e:
        print("AI-fout:", e, flush=True)
        return fout(t("ai_error", lang))
    now = datetime.utcnow()
    q = Quote(
        company_id=c.id, number=f"{c.prefix or ''}{now.year}-{c.next_number:03d}", status="concept", lang=qlang,
        customer_name=data["customer_name"], customer_company=data["customer_company"],
        customer_email=data["customer_email"], customer_address=data["customer_address"],
        title=data["title"], intro=data["intro"], closing=data["closing"],
        lines_json=json.dumps(data["lines"], ensure_ascii=False),
        notes_json=json.dumps(data["notes"], ensure_ascii=False),
        request_text=wish, date=now, valid_until=now + timedelta(days=c.validity_days or 30),
    )
    c.next_number = (c.next_number or 1) + 1
    db.add(q)
    db.commit()
    if via_js:
        return JSONResponse({"url": f"/offerte/{q.id}"})
    return go(f"/offerte/{q.id}")


@app.get("/offerte/{qid}", response_class=HTMLResponse)
def quote_edit(qid: int, request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    q = own_quote(db, c, qid)
    lines = lines_of(q)
    products = db.query(Product).filter(Product.company_id == c.id).order_by(Product.name).all()
    return render(request, "edit.html", c, lang, q=q, lines=lines, notes=notes_of(q), tot=totals(lines),
                  statuses=STATUSES, public_url=f"{base_url(request)}/q/{q.token}",
                  products_json=json.dumps([{"name": p.name, "unit": p.unit, "price": p.price, "vat": p.vat}
                                            for p in products], ensure_ascii=False))


@app.post("/offerte/{qid}")
def quote_save(qid: int, request: Request, db=Depends(get_db),
               customer_name: str = Form(""), customer_company: str = Form(""), customer_email: str = Form(""),
               customer_address: str = Form(""), title: str = Form(""), intro: str = Form(""),
               closing: str = Form(""), lines_json: str = Form("[]"), valid_until: str = Form(""),
               qlang: str = Form("nl"), next: str = Form("")):
    c, lang = company_ctx(request, db)
    q = own_quote(db, c, qid)
    try:
        raw = json.loads(lines_json)
    except ValueError:
        raw = []
    lines = []
    for ln in raw if isinstance(raw, list) else []:
        desc = str(ln.get("description") or "").strip()
        if not desc:
            continue
        price = ln.get("price")
        price = None if price in (None, "") else round(parse_float(price), 2)
        lines.append({"description": desc[:500], "qty": parse_float(ln.get("qty"), 1.0),
                      "unit": str(ln.get("unit") or "")[:50], "price": price,
                      "vat": parse_float(ln.get("vat"), c.default_vat)})
    q.customer_name, q.customer_company = customer_name.strip(), customer_company.strip()
    q.customer_email, q.customer_address = customer_email.strip(), customer_address.strip()
    q.title, q.intro, q.closing = title.strip(), intro.strip(), closing.strip()
    q.lines_json = json.dumps(lines, ensure_ascii=False)
    q.lang = qlang if qlang in LANGS else q.lang
    try:
        q.valid_until = datetime.strptime(valid_until, "%Y-%m-%d") if valid_until else None
    except ValueError:
        pass
    db.commit()
    if next == "pdf":
        return go(f"/offerte/{q.id}/pdf")
    if next == "send":
        return go(f"/offerte/{q.id}/versturen")
    flash(request, t("saved", lang))
    return go(f"/offerte/{q.id}")


@app.post("/offerte/{qid}/status")
def quote_status(qid: int, request: Request, status: str = Form(...), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    q = own_quote(db, c, qid)
    if status in STATUSES:
        q.status = status
        if status in ("akkoord", "afgewezen") and not q.decided_at:
            q.decided_at = datetime.utcnow()
        if status in ("concept", "verstuurd"):
            q.decided_at, q.decided_by = None, ""
        db.commit()
    return go(f"/offerte/{q.id}")


@app.post("/offerte/{qid}/verwijderen")
def quote_delete(qid: int, request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    q = own_quote(db, c, qid)
    db.delete(q)
    db.commit()
    return go("/offertes")


@app.post("/offerte/{qid}/kopie")
def quote_copy(qid: int, request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    q = own_quote(db, c, qid)
    now = datetime.utcnow()
    n = Quote(company_id=c.id, number=f"{c.prefix or ''}{now.year}-{c.next_number:03d}", lang=q.lang,
              customer_name=q.customer_name, customer_company=q.customer_company, customer_email=q.customer_email,
              customer_address=q.customer_address, title=q.title, intro=q.intro, closing=q.closing,
              lines_json=q.lines_json, notes_json="[]", request_text=q.request_text, date=now,
              valid_until=now + timedelta(days=c.validity_days or 30))
    c.next_number = (c.next_number or 1) + 1
    db.add(n)
    db.commit()
    return go(f"/offerte/{n.id}")


@app.get("/offerte/{qid}/pdf")
def quote_pdf_route(qid: int, request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    q = own_quote(db, c, qid)
    return Response(quote_pdf(request, q), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{pdf_name(q)}"'})


@app.get("/offerte/{qid}/versturen", response_class=HTMLResponse)
def send_page(qid: int, request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    q = own_quote(db, c, qid)
    url = f"{base_url(request)}/q/{q.token}"
    greet = q.customer_name.split(" ")[0] if q.customer_name else ""
    subject = d("mail_subject", q.lang, n=q.number, c=c.name)
    body = d("mail_body", q.lang, k=greet, n=q.number, l=url, c=c.name)
    return render(request, "send.html", c, lang, q=q, subject=subject, body=body, mail_ok=mail_ready(),
                  public_url=url)


@app.post("/offerte/{qid}/versturen")
def send_quote(qid: int, request: Request, to: str = Form(...), subject: str = Form(...), body: str = Form(...),
               db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    q = own_quote(db, c, qid)
    if c.is_demo:
        flash(request, t("demo_no_send", lang), "fout")
        return go(f"/offerte/{q.id}")
    if not c.access_ok():
        flash(request, t("trial_over", lang), "fout")
        return go(f"/offerte/{q.id}")
    if not mail_ready():
        flash(request, t("mail_not_set", lang), "fout")
        return go(f"/offerte/{q.id}")
    try:
        send_quote_mail(c, to.strip(), subject.strip(), body, quote_pdf(request, q), pdf_name(q))
    except Exception as e:
        print("Mailfout:", e, flush=True)
        flash(request, f"{t('send_failed', lang)} {e}", "fout")
        return go(f"/offerte/{q.id}/versturen")
    q.status = "verstuurd" if q.status == "concept" else q.status
    q.sent_at = datetime.utcnow()
    if not q.customer_email:
        q.customer_email = to.strip()
    db.commit()
    flash(request, t("sent_ok", lang))
    return go(f"/offerte/{q.id}")


# ---------- prijslijst ----------
@app.get("/prijslijst", response_class=HTMLResponse)
def products_page(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    products = db.query(Product).filter(Product.company_id == c.id).order_by(Product.name).all()
    return render(request, "products.html", c, lang, products=products)


def demo_block(request, c, lang):
    if c.is_demo:
        flash(request, t("demo_banner", lang), "fout")
        return True
    return False


@app.post("/prijslijst/nieuw")
def product_add(request: Request, name: str = Form(...), description: str = Form(""), unit: str = Form(""),
                price: str = Form("0"), vat: str = Form(""), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if demo_block(request, c, lang):
        return go("/prijslijst")
    if name.strip():
        db.add(Product(company_id=c.id, name=name.strip()[:255], description=description.strip(),
                       unit=unit.strip()[:50], price=round(parse_float(price), 2),
                       vat=parse_float(vat, c.default_vat) if vat.strip() else c.default_vat))
        db.commit()
    return go("/prijslijst")


@app.post("/prijslijst/{pid}")
def product_update(pid: int, request: Request, name: str = Form(...), description: str = Form(""),
                   unit: str = Form(""), price: str = Form("0"), vat: str = Form("21"), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if demo_block(request, c, lang):
        return go("/prijslijst")
    p = db.get(Product, pid)
    if not p or p.company_id != c.id:
        raise HTTPException(404)
    p.name, p.description, p.unit = name.strip()[:255], description.strip(), unit.strip()[:50]
    p.price, p.vat = round(parse_float(price), 2), parse_float(vat, c.default_vat)
    db.commit()
    flash(request, t("saved", lang))
    return go("/prijslijst")


@app.post("/prijslijst/{pid}/verwijderen")
def product_delete(pid: int, request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if demo_block(request, c, lang):
        return go("/prijslijst")
    p = db.get(Product, pid)
    if p and p.company_id == c.id:
        db.delete(p)
        db.commit()
    return go("/prijslijst")


@app.post("/prijslijst-inlezen")
def product_import(request: Request, text: str = Form(...), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if demo_block(request, c, lang):
        return go("/prijslijst")
    if not ai_allowed(f"c:{c.id}", 120):
        flash(request, t("ai_error", lang), "fout")
        return go("/prijslijst")
    try:
        items = ai.import_pricelist(text[:20000], c)
    except ai.AIError as e:
        print("AI-fout import:", e, flush=True)
        flash(request, t("ai_error", lang), "fout")
        return go("/prijslijst")
    for it in items:
        db.add(Product(company_id=c.id, **it))
    db.commit()
    flash(request, f"{len(items)} {t('imported', lang)}")
    return go("/prijslijst")


# ---------- instellingen ----------
@app.get("/instellingen", response_class=HTMLResponse)
def settings_page(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    return render(request, "settings.html", c, lang, welcome=request.query_params.get("welkom") == "1")


@app.post("/instellingen")
async def settings_save(request: Request, db=Depends(get_db), logo: UploadFile | None = File(None)):
    c, lang = company_ctx(request, db)
    if demo_block(request, c, lang):
        return go("/instellingen")
    form = await request.form()
    for f in ["name", "address", "postcode_city", "country", "phone", "website", "coc", "vat_no", "iban",
              "prefix", "terms"]:
        if f in form:
            setattr(c, f, str(form.get(f) or "").strip())
    if not c.name:
        c.name = "—"
    acc = str(form.get("accent") or "")
    if len(acc) == 7 and acc.startswith("#"):
        c.accent = acc
    c.default_vat = parse_float(form.get("default_vat"), c.default_vat)
    c.validity_days = int(parse_float(form.get("validity_days"), c.validity_days or 30)) or 30
    if form.get("lang") in LANGS:
        c.lang = form.get("lang")
    if form.get("remove_logo") == "1":
        c.logo_data = ""
    if logo is not None and logo.filename:
        data = await logo.read()
        if len(data) <= 1_000_000 and (logo.content_type or "").startswith("image/"):
            c.logo_data = f"data:{logo.content_type};base64," + base64.b64encode(data).decode()
    db.commit()
    flash(request, t("saved", c.lang))
    return go("/instellingen")


# ---------- klantpagina ----------
@app.get("/q/{token}", response_class=HTMLResponse)
def public_quote(token: str, request: Request, db=Depends(get_db)):
    q = db.query(Quote).filter(Quote.token == token).first()
    if not q:
        raise HTTPException(404)
    lines = lines_of(q)
    ql = q.lang or "nl"
    return render(request, "public.html", None, ql, q=q, co=q.company, lines=lines, tot=totals(lines),
                  D=lambda k, **kw: d(k, ql, **kw), done=request.query_params.get("klaar"))


@app.post("/q/{token}")
def public_decide(token: str, request: Request, action: str = Form(...), name: str = Form(""), db=Depends(get_db)):
    q = db.query(Quote).filter(Quote.token == token).first()
    if not q:
        raise HTTPException(404)
    if q.status not in ("akkoord", "afgewezen"):
        q.status = "akkoord" if action == "akkoord" else "afgewezen"
        q.decided_at = datetime.utcnow()
        q.decided_by = name.strip()[:255] or q.customer_name
        db.commit()
    return go(f"/q/{token}?klaar=1")


@app.get("/q/{token}/pdf")
def public_pdf(token: str, request: Request, db=Depends(get_db)):
    q = db.query(Quote).filter(Quote.token == token).first()
    if not q:
        raise HTTPException(404)
    return Response(quote_pdf(request, q), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{pdf_name(q)}"'})


# ---------- beheer (alleen Marcel) ----------
def need_admin(request, db):
    c = need_company(request, db)
    if not ADMIN_EMAIL or c.email != ADMIN_EMAIL:
        raise HTTPException(404)
    return c


@app.get("/beheer", response_class=HTMLResponse)
def admin_page(request: Request, db=Depends(get_db)):
    c = need_admin(request, db)
    companies = db.query(Company).filter(Company.is_demo == False).order_by(Company.created_at.desc()).all()  # noqa: E712
    counts = {x.id: db.query(Quote).filter(Quote.company_id == x.id).count() for x in companies}
    subs = {}
    for s_ in db.query(AppSub).all():
        subs.setdefault(s_.company_id, {})[s_.app] = s_.status
    apps = [(m["key"], f"Maat {m['name']} (€{m['price']:.0f})") for m in K.MATEN] + \
        [(a["key"], a["name"]) for a in K.APPS] + [("videoplus", "Video Ads Plus (40)"), ("controlroom", "Control room (oud)"),
                                                       (K.VRIEND, "Vriendenaccount (alles gratis)")]
    from .verbruik import overzicht
    return render(request, "admin.html", c, c.lang, companies=companies, counts=counts, now=datetime.utcnow(),
                  subs=subs, apps=apps, verbruik=overzicht(db, 30))


# ---------- de plaatsmachine: Marcels eigen filmpjes rechtstreeks op sociale media ----------
@app.get("/beheer/plaatsen", response_class=HTMLResponse)
def plaatser_pagina(request: Request, db=Depends(get_db)):
    if "isSuccess" in request.query_params:
        ander = PL.terug_adres(f"https://{request.url.hostname}")
        if ander:
            return go(f"{ander}/beheer/plaatsen?{request.url.query}")
    c = need_admin(request, db)
    try:
        tekst, soort = PL.koppel_melding(request.query_params)
    except Exception as ex:
        PL.log(f"terugkomst van het inloggen mislukt: {ex}")
        tekst, soort = "Post for Me geeft nu geen antwoord. Kijk hieronder of het account erbij staat.", "fout"
    if tekst:       # terug van het inloggen: melding laten zien en het adres weer schoon maken
        flash(request, tekst, soort)
        return go("/beheer/plaatsen")
    lijst, filmpjes, fout = [], [], ""
    if PL.sleutel_aanwezig():
        try:
            lijst = PL.accounts()
        except Exception as ex:
            PL.log(f"accounts opvragen mislukt: {ex}")
            fout = "Post for Me geeft nu geen antwoord. Probeer het zo nog eens."
    try:
        filmpjes = PL.overzicht(db)
    except Exception as ex:
        PL.log(f"plan lezen mislukt: {ex}")
    return render(request, "plaatser.html", c, c.lang, sleutel=PL.sleutel_aanwezig(), accounts=lijst,
                  filmpjes=filmpjes, fout=fout,
                  volgende=next((f["account"] for f in filmpjes if f["platform"] == "Instagram"
                                 and f["account"] not in [x["naam"] for x in lijst]), ""))


@app.post("/beheer/plaatsen/sleutel")
def plaatser_sleutel(request: Request, sleutel: str = Form(""), db=Depends(get_db)):
    need_admin(request, db)
    fout = PL.sleutel_bewaren(sleutel)
    if fout:
        flash(request, fout, "fout")
    else:
        flash(request, "De sleutel staat erin en werkt.")
    return go("/beheer/plaatsen")


@app.post("/beheer/plaatsen/koppel/{platform}")
def plaatser_koppel(platform: str, request: Request, naam: str = Form(""), db=Depends(get_db)):
    need_admin(request, db)
    if not naam.strip():
        flash(request, "Vul eerst in welk account je wilt koppelen.", "fout")
        return go("/beheer/plaatsen")
    if platform not in PL.KOPPELBAAR or not PL.sleutel_aanwezig():
        raise HTTPException(404)
    try:
        url = PL.koppel_link(platform, naam, f"https://{request.url.hostname}")
        # Niet meteen doorsturen: na een tik opent een iPad of iPhone de Instagram-app, en die kent de koppelpagina
        # niet. Gaat de pagina na een paar tellen vanzelf verder, dan blijft hij in de browser.
        return render(request, "doorsturen.html", None, "nl", url=url)
    except Exception as ex:
        PL.log(f"koppelen mislukt: {ex}")
        flash(request, "Koppelen lukt nu niet. Zeg het tegen Claude, die kan zien wat er misging.", "fout")
        return go("/beheer/plaatsen")


@app.get("/beheer/cijfers", response_class=HTMLResponse)
def cijfers_pagina(request: Request, week: str = "", db=Depends(get_db)):
    c = need_admin(request, db)
    try:
        w = CF.maandag(date.fromisoformat(week)) if week else CF.maandag()
    except ValueError:
        w = CF.maandag()
    return render(request, "cijfers.html", c, "nl", r=CF.rapport(db, w), weken=CF.weken(db), deze_week=CF.maandag(),
                  nl=CF.nl, kort=CF._kort)


@app.post("/beheer/cijfers/ververs")
def cijfers_ververs(request: Request, db=Depends(get_db)):
    need_admin(request, db)
    try:
        if not PL.sleutel_aanwezig() or not PL.accounts():
            flash(request, "Koppel eerst Instagram bij Filmpjes plaatsen.", "fout")
        else:
            CF.ophalen()
            flash(request, "De cijfers zijn bijgewerkt.")
    except Exception as ex:
        CF.log(f"bijwerken mislukt: {ex}")
        flash(request, "Niet alle cijfers konden worden opgehaald. Probeer het later nog eens.", "fout")
    return go("/beheer/cijfers")


@app.post("/beheer/{cid}")
def admin_action(cid: int, request: Request, action: str = Form(...), db=Depends(get_db)):
    need_admin(request, db)
    x = db.get(Company, cid)
    if not x or x.is_demo:
        raise HTTPException(404)
    now = datetime.utcnow()
    if action == "maand":
        start = x.paid_until if x.paid_until and x.paid_until > now else now
        x.paid_until = start + timedelta(days=31)
    elif action == "proef":
        x.trial_ends = max(x.trial_ends or now, now) + timedelta(days=TRIAL_DAYS)
    elif action == "extra10":
        db.add(VideoExtra(company_id=x.id, maand=now.strftime("%Y-%m"), aantal=10))
    elif action == "aanuit":
        x.is_active = not x.is_active
    elif action.startswith("app:"):
        _, key, nieuw = (action.split(":") + ["", ""])[:3]
        if (key in K.APP_KEYS or key == K.VRIEND) and nieuw in ("actief", "uit"):
            sub = db.query(AppSub).filter(AppSub.company_id == x.id, AppSub.app == key).first()
            if not sub:
                sub = AppSub(company_id=x.id, app=key)
                db.add(sub)
            sub.status = nieuw
            sub.updated_at = now
    db.commit()
    LB.log(f"BEHEER-ACTIE #{x.id} | {x.email} | {action}")
    return go("/beheer")


# ---------- Echte video: proef met Kling via fal.ai (alleen Marcel) ----------
from html import escape as _esc
from . import kling as KL

KLING_TESTS: list[dict] = []   # alleen in het geheugen; na een herstart weg (het is een proef)


@app.get("/kling-proef", response_class=HTMLResponse)
def kling_page(request: Request, db=Depends(get_db)):
    need_admin(request, db)
    for t_ in KLING_TESTS:
        for job in t_["jobs"].values():
            KL.stand(job)
    bezig = any(j.get("status") not in ("klaar", "mislukt") for t_ in KLING_TESTS for j in t_["jobs"].values())
    rijen = ""
    for t_ in reversed(KLING_TESTS):
        cellen = ""
        for key, job in t_["jobs"].items():
            m = KL.MODELLEN[key]
            if job.get("status") == "klaar":
                inhoud = (f'<video src="{_esc(job["url"])}" controls playsinline loop style="width:100%;border-radius:8px"></video>'
                          f'<p>Klaar in {job.get("duur", "?")} sec</p>')
            elif job.get("status") == "mislukt":
                inhoud = f'<p style="color:#b00">Mislukt: {_esc(job.get("fout", ""))}</p>'
            else:
                inhoud = "<p>⏳ Bezig… (duurt meestal 1 à 3 minuten)</p>"
            cellen += (f'<div style="flex:1;min-width:260px"><h3>{m["naam"]}</h3><p style="color:#666">{m["prijs"]}</p>'
                       f'{inhoud}</div>')
        rijen += (f'<div style="border:1px solid #ddd;border-radius:12px;padding:16px;margin:16px 0">'
                  f'<img src="{_esc(t_["foto"])}" style="max-height:140px;border-radius:8px"><div style="display:flex;gap:16px;flex-wrap:wrap">{cellen}</div></div>')
    melding = "" if KL.klaar() else '<p style="color:#b00">FAL_KEY ontbreekt op de server.</p>'
    ververs = '<meta http-equiv="refresh" content="15">' if bezig else ""
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
{ververs}<title>Echte video – proef</title></head>
<body style="font-family:-apple-system,system-ui,sans-serif;max-width:900px;margin:24px auto;padding:0 16px">
<h1>Echte video – proef</h1>
<p>Kies één productfoto. Er worden twee bewegende shots van 5 seconden gemaakt: met Kling Pro en met Kling Standard.
Deze pagina ververst zichzelf tot ze klaar zijn.</p>{melding}
<form method="post" action="/kling-proef" enctype="multipart/form-data" style="background:#f5f5f7;padding:16px;border-radius:12px">
<p><input type="file" name="foto" accept="image/*" required style="font-size:18px"></p>
<p><button type="submit" style="font-size:20px;padding:12px 24px;border-radius:10px;background:#111;color:#fff;border:0">Maak de twee shots</button></p>
</form>{rijen}<p><a href="/beheer">← terug naar beheer</a></p></body></html>""")


@app.post("/kling-proef")
async def kling_start(request: Request, foto: UploadFile = File(...), db=Depends(get_db)):
    c = need_admin(request, db)
    data = await foto.read()
    mime = (foto.content_type or "").lower()
    if not KL.klaar() or not mime.startswith("image/") or not data or len(data) > 8 * 1024 * 1024:
        return go("/kling-proef")
    m = Media(company_id=c.id, mime=mime, data=data)
    db.add(m)
    db.commit()
    url = f"{base_url(request)}/media/{m.token}"
    jobs = {}
    for key in KL.MODELLEN:
        try:
            jobs[key] = KL.start(key, url)
        except Exception as ex:
            print("Kling-proef mislukt:", ex)
            jobs[key] = {"status": "mislukt", "fout": str(ex)[:300]}
    KLING_TESTS.append({"foto": url, "jobs": jobs})
    return go("/kling-proef")


# ---------- De vergaderkamer: robotfilmpjes voor het wachtscherm (alleen Marcel) ----------
from . import zaal as ZA
from .models import ZaalClip


@app.get("/zaal-maken", response_class=HTMLResponse)
def zaal_page(request: Request, db=Depends(get_db)):
    c = need_admin(request, db)
    ZA.bijwerken(db, c.id)
    lijst = db.query(ZaalClip).order_by(ZaalClip.id).all()
    bezig = any(x.status == "bezig" for x in lijst)
    rijen = ""
    for x in lijst:
        if x.status == "klaar":
            inhoud = f'<video src="/media/{x.token}" muted loop playsinline autoplay style="width:100%;border-radius:10px"></video>'
        elif x.status == "mislukt":
            inhoud = '<p style="color:#b00">Mislukt</p>'
        else:
            inhoud = "<p>⏳ Bezig…</p>"
        rijen += f'<div style="background:#fff;border-radius:12px;padding:10px"><b>{_esc(x.scene)}</b>{inhoud}</div>'
    ververs = '<meta http-equiv="refresh" content="20">' if bezig else ""
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
{ververs}<title>Vergaderkamer maken</title></head>
<body style="font-family:-apple-system,system-ui,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;background:#F7F4EE">
<h1>De vergaderkamer</h1>
<p>Kies de foto van de vergaderkamer met de vijf robots. De server maakt er 8 korte scènes van (± $2). Deze pagina ververst zichzelf tot alles klaar is; dat duurt meestal 5 à 10 minuten.</p>
<form method="post" action="/zaal-maken" enctype="multipart/form-data" style="background:#fff;padding:16px;border-radius:12px">
<p><input type="file" name="foto" accept="image/*" required style="font-size:18px"></p>
<p><button type="submit" style="font-size:20px;padding:12px 24px;border-radius:10px;background:#18A58C;color:#fff;border:0">Maak de 8 scènes</button></p>
</form>
<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px;margin-top:18px">{rijen}</div>
<p><a href="/beheer">← terug naar beheer</a></p></body></html>""")


@app.post("/zaal-maken")
async def zaal_start(request: Request, foto: UploadFile = File(...), db=Depends(get_db)):
    c = need_admin(request, db)
    data = await foto.read()
    mime = (foto.content_type or "").lower()
    if not KL.klaar() or not mime.startswith("image/") or not data:
        return go("/zaal-maken")
    m = Media(company_id=c.id, mime=mime, data=data)
    db.add(m)
    db.commit()
    ZA.start_alles(db, f"{base_url(request)}/media/{m.token}")
    return go("/zaal-maken")


# ---------- Voor wie werk je? (klanten van de gebruiker; het hele kantoor werkt mee) ----------
from . import klanten as KLT
from .models import Klant
from urllib.parse import quote as _q


@app.get("/klanten", response_class=HTMLResponse)
def klanten_page(request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    lijst = db.query(Klant).filter(Klant.company_id == c.id).order_by(Klant.id.desc()).all()
    q = request.query_params
    vooraf = {v: (q.get(v) or "")[:1500] for v in ("naam", "website", "doel", "wens", "kanalen", "doeltaal")}
    return render(request, "klanten.html", c, lang, lijst=lijst, doelen=KLT.DOELEN, vooraf=vooraf,
                  toon_form=bool(q.get("nieuw")) or not lijst,
                  kl_over=max(0, _kl_max(db, c) - KLT.deze_maand(db, c.id)), kl_max=_kl_max(db, c))


def _kl_max(db, c):
    m = maat_van(db, c)
    if m:
        return m["plannen"]
    return KLT.MAX_PLUS if video_plus(db, c) else KLT.MAX_PER_MAAND


@app.post("/klanten")
def klanten_nieuw(request: Request, naam: str = Form(...), website: str = Form(...), doel: str = Form("klanten"),
                  wens: str = Form(""), doeltaal: str = Form(""), kanalen: str = Form(""), diepte: str = Form("snel"), db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    if c.is_demo:
        return go("/aanmelden")
    if KLT.deze_maand(db, c.id) >= _kl_max(db, c):
        flash(request, K.k("kl_limiet", lang, n=_kl_max(db, c)), "fout")
        return go("/klanten")
    k = Klant(company_id=c.id, naam=naam.strip()[:255], website=website.strip()[:255],
              doel=doel if doel in KLT.DOELEN else "klanten", wens=wens.strip()[:1000], lang=lang,
              doeltaal=doeltaal if doeltaal in ("nl", "en", "de", "fr", "es") else "", kanalen=kanalen.strip()[:1500],
              diepte="grondig" if diepte == "grondig" else "snel")
    db.add(k)
    db.commit()
    KLT.start(k.id)
    return go(f"/klanten/{k.id}")


@app.get("/klanten/{kid}", response_class=HTMLResponse)
def klant_page(kid: int, request: Request, db=Depends(get_db)):
    c, lang = company_ctx(request, db)
    k = db.query(Klant).filter(Klant.id == kid, Klant.company_id == c.id).first()
    if not k:
        return go("/klanten")
    if k.status in ("pending", "processing") and k.created_at and (datetime.utcnow() - k.created_at).total_seconds() > 40 * 60:
        k.status, k.error = "failed", "duurde te lang"
        db.commit()
    plan = {}
    try:
        plan = KLT.netjes(json.loads(k.plan)) if k.plan else {}
    except ValueError:
        pass
    site = k.website if k.website.startswith("http") else "https://" + k.website
    filmtaal = k.doeltaal or ""
    filmlinks = [f"/video?titel={_q(f.get('titel',''))}&omschrijving={_q(f.get('omschrijving',''))}&winkel={_q(k.naam)}&site={_q(site)}&taal={filmtaal}"
                 for f in plan.get("filmpjes", [])]
    from . import zaal as ZA
    return render(request, "klant.html", c, lang, k=k, plan=plan, filmlinks=filmlinks,
                  clips=ZA.speel(db) if k.status in ("pending", "processing") else [])


@app.get("/zaal-film/{n}")
def zaal_film(n: int, request: Request, db=Depends(get_db)):
    """Openbaar: robotfilmpje nummer n uit de vergaderkamer (voor de website)."""
    from . import zaal as ZA
    licht = ZA.bestanden()
    if licht:
        return RedirectResponse(licht[n % len(licht)], status_code=302,
                                headers={"Access-Control-Allow-Origin": "*"})
    lijst = ZA.clips(db)
    if not lijst:
        raise HTTPException(404)
    resp = media(lijst[n % len(lijst)], request, db)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp


@app.get("/zaal-aantal")
def zaal_aantal(db=Depends(get_db)):
    from . import zaal as ZA
    return JSONResponse({"n": len(ZA.bestanden() or ZA.clips(db))}, headers={"Access-Control-Allow-Origin": "*"})
