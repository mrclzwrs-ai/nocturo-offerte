"""Search & Analyze voor klanten van Nocturo.

Per klant: elke werkdag één ronde. De app zoekt webwinkels in de gekozen landen, bekijkt hun
website en laat Claude een persoonlijke mail schrijven over het aanbod van de klant. De mail
gaat vanaf het eigen e-mailadres van de klant (SMTP, bijv. Gmail met een app-wachtwoord).
Een winkel krijgt van dezelfde klant nooit twee keer een mail.
"""
import base64
import hashlib
import os
import threading
import traceback
from datetime import datetime, timedelta
from email.utils import make_msgid

import requests
from cryptography.fernet import Fernet

from ..models import Company, SALead, SAProfiel, SessionLocal
from . import detective as det
from . import outreach_core as oc
from . import taalcheck

LIJST_URL = "https://raw.githubusercontent.com/mrclzwrs-ai/Shopify-outreach-app/main/shopify_winkels.txt"
LIJST_PAD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shopify_winkels.txt")
MAX_PER_DAG = 25   # absolute bovengrens; per klant geldt het aantal van zijn maat (Basis 5, Plus 10, Pro 25)
LANDEN = ["NL", "BE", "DE", "UK", "US", "ES"]

TAALNAAM = {"NL": "Nederlands", "EN": "Engels", "DE": "Duits", "ES": "Spaans"}

SYSTEEM = """Je schrijft namens een ondernemer een eerste, korte mail aan een webwinkel die hem nog niet kent.
Wat de ondernemer aanbiedt staat hieronder bij AANBOD. De methode is "Verkopen blijft mensenwerk".
Wat we geleerd hebben: lange mails die de winkel zijn eigen producten navertellen, met uitleg en een gratis proef,
kregen na 158 verstuurde mails maar één (afwijzend) antwoord. Deze mail moet dus anders:
- KORT: hooguit 70 woorden in de mail zelf, in 3 korte alinea's. Iemand moet hem in 15 seconden gelezen hebben.
- Zin 1: één echte, concrete observatie over DEZE winkel (één product, hun stijl of hun verhaal), gewoon gezegd zoals
  een mens dat zegt. Niet de catalogus navertellen, geen lijstje, geen "I came across", geen overdreven complimenten.
  Verzin nooit iets wat niet in de tekst staat.
- Zin 2-3: één herkenbaar probleem in hun wereld (bijv.: mooie producten, maar mensen scrollen voorbij foto's, en zelf
  filmpjes maken kost tijd), en in één zin wat het aanbod daaraan doet. Geen opsomming van functies.
- Staat er in het AANBOD een gratis proefperiode (bijv. "de eerste week gratis"), noem die dan in één korte zin
  direct na de vraag (bijv. "You can try it free for the first 7 days."). Dat is ons vaste verkoopsysteem.
  Bied verder NIETS extra gratis aan: geen gratis voorbeeld, geen gratis filmpje, geen korting. Noem geen prijzen.
- Geen kritiek op hun website, geen druk, geen nep-urgentie, geen beloftes over omzet.
- Eindig met één simpele vraag die ze met één woord kunnen beantwoorden (bijv. "Is video iets waar jullie dit jaar
  mee aan de slag willen?").
- Onderwerp: 2 tot 5 woorden, persoonlijk en rustig, alsof een mens het typt, geen reclametaal, geen uitroeptekens.
  Het onderwerp staat ALTIJD in dezelfde taal als de mail. Voorbeeld per taal: Engels "your Legacy Flap Set",
  Nederlands "jullie Legacy Flap Set", Duits "euer Legacy Flap Set", Spaans "vuestro Legacy Flap Set".
Regels:
- Geen namen van medewerkers of eigenaren en geen privégegevens. Begin gewoon met "Hi," / "Hoi," / "Hallo," (in de taal van de mail).
- Schrijf onderwerp én mail volledig in de gevraagde taal, ook als deze opdracht in het Nederlands is.
  Alleen het rapport is altijd in het Nederlands.
- Zet de link precies zoals gegeven één keer onder de vraag. Eindig met een groet en de naam van de afzender.
Antwoord ALLEEN met geldige JSON:
{"rapport": "3 tot 5 korte zinnen in het Nederlands", "onderwerp": "korte, persoonlijke onderwerpregel in de taal van de mail", "mail": "de volledige mailtekst in de gevraagde taal"}"""


# De nieuwe brief (dec 2026): laat een filmpje zien in plaats van erover te vertellen.
SYSTEEM_FILM = """Je schrijft namens Marcel, een ondernemer, een eerste, korte mail aan een webwinkel die hem nog niet kent.
Wat hij aanbiedt staat hieronder bij AANBOD. Deze mail LAAT een filmpje ZIEN in plaats van erover te vertellen.
Volg precies deze opbouw, met een lege regel ertussen, samen hooguit 65 woorden:
1. "Hi," / "Hoi," / "Hallo," / "Hola," (in de taal van de mail).
2. Eén zin: één echte, concrete observatie over één product of het verhaal van DEZE winkel, zoals een mens het zegt.
   Verzin nooit iets wat niet in de tekst staat. Geen "I came across", geen overdreven complimenten.
3. Twee zinnen: ik heb een app gemaakt die van zo'n productfoto een kort filmpje maakt, en hier is er een die de app
   maakte voor een ander product. Zet daarna de FILMLINK. Doe nooit alsof het filmpje over hun eigen product gaat.
4. Eén vraag die ze met één woord kunnen beantwoorden, bijv. "Would this work for your shop?".
5. Eén zin met de gratis proefweek en de WEBSITE, bijv. "You can try it free for the first 7 days: <WEBSITE>".
6. De naam van de afzender.
Voorbeeld in het Engels:
"Hi,

Your mis-matched sapphire studs caught my eye, one golden peach, one rosy.

I built an app that turns a product photo like that into a short video. Here's one it made for another product:
<FILMLINK>

Would this work for your shop?

You can try it free for the first 7 days: <WEBSITE>

Marcel Zweers – ShopReels"
Regels:
- Bied verder niets gratis aan: geen gratis filmpje van hun product, geen korting. Noem geen prijzen.
- Geen kritiek op hun website, geen druk, geen nep-urgentie, geen beloftes over omzet of bezoekers.
- Geen namen van medewerkers of eigenaren en geen privégegevens.
- FILMLINK en WEBSITE staan er allebei precies één keer in, precies zoals gegeven.
- Onderwerp: 2 tot 5 woorden, persoonlijk en rustig, in dezelfde taal als de mail (Engels "your Legacy Flap Set",
  Nederlands "jullie Legacy Flap Set"). Geen reclametaal, geen uitroeptekens.
- Onderwerp én mail volledig in de gevraagde taal; alleen het rapport is altijd in het Nederlands.
Antwoord ALLEEN met geldige JSON:
{"rapport": "3 tot 5 korte zinnen in het Nederlands", "onderwerp": "onderwerpregel in de taal van de mail", "mail": "de volledige mailtekst in de gevraagde taal"}"""

# Eén kort berichtje na een week, alleen aan wie niets liet horen.
HERINNER_NA_DAGEN = 7
HERINNER_TOT_DAGEN = 21
HERINNERING = {
    "EN": "Hi,\n\nJust one short follow-up to my note from last week, then I'll leave you in peace.\n\nWould short product videos be useful for your shop? A simple yes or no is fine.\n\n{link}\n\n{afzender}",
    "NL": "Hoi,\n\nNog één kort berichtje over mijn mail van vorige week, daarna laat ik jullie met rust.\n\nZouden korte productfilmpjes iets zijn voor jullie winkel? Een simpel ja of nee is genoeg.\n\n{link}\n\n{afzender}",
    "DE": "Hallo,\n\nnur eine kurze Nachfrage zu meiner Mail von letzter Woche, danach lasse ich euch in Ruhe.\n\nWären kurze Produktvideos etwas für euren Shop? Ein einfaches Ja oder Nein reicht.\n\n{link}\n\n{afzender}",
    "ES": "Hola,\n\nsolo un breve mensaje sobre mi correo de la semana pasada, y después os dejo tranquilos.\n\n¿Serían útiles los vídeos cortos de producto para vuestra tienda? Basta con un sí o un no.\n\n{link}\n\n{afzender}",
}


# ---------- wachtwoord versleutelen ----------
def _fernet():
    geheim = os.environ.get("SECRET_KEY") or "dev"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("sa:" + geheim).encode()).digest()))


def versleutel(pw: str) -> str:
    return _fernet().encrypt(pw.encode()).decode() if pw else ""


def ontsleutel(tok: str) -> str:
    try:
        return _fernet().decrypt(tok.encode()).decode() if tok else ""
    except Exception:
        return ""


# ---------- de winkellijst ----------
def lijst_bijwerken():
    """Haalt de wekelijks bijgewerkte lijst met Shopify-winkels op (hooguit één keer per dag)."""
    try:
        if os.path.exists(LIJST_PAD) and (datetime.now().timestamp() - os.path.getmtime(LIJST_PAD)) < 86400:
            return
        r = requests.get(LIJST_URL, timeout=60)
        if r.ok and len(r.text) > 1000:
            with open(LIJST_PAD, "w", encoding="utf-8") as f:
                f.write(r.text)
    except Exception as ex:
        print("Winkellijst ophalen mislukt:", ex, flush=True)


# ---------- de mail ----------
def schrijf_mail(lead, profiel, ai=None, film=""):
    """Geeft (onderwerp, tekst, rapport) of None als het niet lukt. Met film: de nieuwe brief met voorbeeldfilmpje."""
    tekst, reden = det.verzamel_winkeltekst(lead["website"])
    if tekst is None:
        return None
    taal = lead.get("taal", "EN")
    naam = lead.get("winkelnaam") or lead.get("domein")
    if oc.is_rare_naam(naam):
        naam = lead.get("domein")
    prompt = (f"AANBOD van de ondernemer:\n{profiel.aanbod}\n\nWinkel: {naam}\nWebsite: {lead['website']}\n"
              f"Taal van de mail: {TAALNAAM.get(taal, 'Engels')}\nAfzender (naam onder de mail): {profiel.afzender}\n"
              + (f"FILMLINK: {film}\nWEBSITE: {profiel.link}" if film else f"Link: {profiel.link}") + "\n\n"
              f"Openbare tekst van hun website:\n\"\"\"\n{tekst}\n\"\"\"\n\n"
              f"Let op: onderwerp en mail allebei volledig in het {TAALNAAM.get(taal, 'Engels')}.")
    data, extra = None, ""
    for _ in range(3):
        try:
            antwoord = ai(prompt + extra) if ai else _vraag(prompt + extra, SYSTEEM_FILM if film else SYSTEEM)
            poging = det._lees_json(antwoord)
            fout = taalcheck.verkeerd(poging["onderwerp"], poging["mail"], taal)
        except Exception:
            continue
        if not fout and film and (poging["mail"].count(film) != 1 or poging["mail"].count(profiel.link) != 1):
            extra = "\n\nJe vorige versie was fout: FILMLINK en WEBSITE moeten er allebei precies één keer in staan. Schrijf het opnieuw."
            continue
        if not fout:
            data = poging
            break
        print(f"S&A taalcontrole: {lead.get('domein', '')} – {fout} niet in {taal} – {poging['onderwerp']}", flush=True)
        extra = f"\n\nJe vorige versie was fout: het {fout} was niet in het {TAALNAAM.get(taal, 'Engels')}. Schrijf het opnieuw."
    if not data:
        return None     # liever geen brief dan een brief in de verkeerde taal
    mail = data["mail"].strip()
    if profiel.link and profiel.link not in mail:
        mail += f"\n\n{profiel.link}"
    afmeld = oc.AFMELD_ZIN.get(taal, oc.AFMELD_ZIN["EN"]) + "\n" + oc.afmeld_link(profiel.smtp_user)
    return data["onderwerp"].strip(), f"{mail}\n\n--\n{afmeld}", data["rapport"].strip()


def _vraag(prompt, opdracht=SYSTEEM):
    from ..ai import MODEL, _client
    from ..methode import met_methode
    systeem = met_methode(opdracht, "stap 3 binnenkomen (een warme, menselijke eerste zin over hun winkel), stap 4 wakker maken (één herkenbare situatie) en stap 8 afsluiten met één makkelijke vraag. Geen druk. Alleen de gratis proefperiode uit het AANBOD noemen, verder niets gratis. De regels hierboven (kort, JSON) gaan altijd voor de methode.")
    msg = _client().messages.create(model=MODEL, max_tokens=2000, system=systeem,
                                    messages=[{"role": "user", "content": prompt}])
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def testmail(profiel) -> tuple[bool, str]:
    return oc.verstuur_mail(profiel.smtp_user, ontsleutel(profiel.smtp_pass), profiel.afzender or profiel.smtp_user,
                            profiel.smtp_user, "Nocturo Search & Analyze: testmail",
                            "Dit is een testmail. Je mailinstellingen werken.", profiel.smtp_server,
                            profiel.smtp_port, afmeldbaar=False)


# ---------- Marcels eigen account (de beheerder) ----------
# Zijn brieven gaan vanaf de servermail (info@shopreelsapp.com, app-wachtwoord in SMTP_PASSWORD),
# dus hij hoeft in het kantoor geen wachtwoord in te typen.
EIGEN_AANBOD = (
    "Ik ben Marcel Zweers en ik heb ShopReels gemaakt: een app voor Shopify-winkels die van je producten "
    "automatisch korte filmpjes maakt, met stem en muziek, en ze op Instagram, TikTok en YouTube zet. "
    "Zo staan je producten in beweging op social media zonder dat je zelf filmpjes hoeft te maken. "
    "De eerste 7 dagen zijn gratis, daarna kies je zelf een abonnement."
)


def admin_email() -> str:
    return os.environ.get("ADMIN_EMAIL", "").strip().lower()


def server_mail():
    """(gebruiker, wachtwoord, server, poort) van de servermail, of None."""
    u, pw = os.environ.get("SMTP_USER", "").strip(), os.environ.get("SMTP_PASSWORD", "").strip()
    if not (u and pw):
        return None
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError:
        port = 587
    return u, pw, host, port


def is_eigen(company_id) -> bool:
    with SessionLocal() as db:
        c = db.get(Company, company_id)
        return bool(c and admin_email() and (c.email or "").lower() == admin_email())


def eigen_proef() -> bool:
    """Proefstand voor Marcels eigen brieven: alles gaat naar hemzelf, niets naar winkels.
    Staat aan tot SA_EIGEN_ECHT=1 op de server is gezet (pas na Marcels akkoord)."""
    return os.environ.get("SA_EIGEN_ECHT", "").strip() != "1"


EIGEN_PAUZE_TOT = "2027-01-04"   # Marcel, 22 dec 2026: brieven stil tijdens de feestdagen, daarna vanzelf weer verder


def eigen_pauze() -> bool:
    """Staan Marcels eigen brieven stil? Datum kan op de server anders gezet worden met SA_EIGEN_PAUZE_TOT."""
    tot = os.environ.get("SA_EIGEN_PAUZE_TOT", "").strip() or EIGEN_PAUZE_TOT
    return datetime.utcnow().strftime("%Y-%m-%d") < tot


# Het voorbeeldfilmpje voor de nieuwe brief: een echt filmpje dat ShopReels maakte, per taal.
# Leeg = nog geen filmpje. Dan gaan er GEEN eigen brieven uit (ook niet na de pauze). EN geldt als er geen eigen taal is.
VOORBEELDFILM = {"EN": ""}


def voorbeeldfilm(taal: str) -> str:
    return VOORBEELDFILM.get(taal) or os.environ.get("SA_VOORBEELDFILM", "").strip() or VOORBEELDFILM.get("EN", "")


def volgende_variant(db, company_id) -> str:
    """Om en om: de brief die tot nu toe het minst verstuurd is (zo krijgen beide er evenveel)."""
    a, b = (db.query(SALead).filter(SALead.company_id == company_id, SALead.variant == v,
                                    SALead.status == "verstuurd").count() for v in "AB")
    return "A" if a <= b else "B"


def _hoort_bij(adres, adressen) -> bool:
    adres = (adres or "").lower()
    dom = adres.split("@")[-1]
    return adres in adressen or (dom not in oc.GRATIS_MAIL and any(x.split("@")[-1] == dom for x in adressen))


def herinneringen(db, p, wachtwoord, server, poort, verstuur, reageerde, mislukt, maximaal, log):
    """Eén kort berichtje aan wie na een week niets liet horen. Nooit een tweede keer, nooit na een reactie of afmelding."""
    nu = datetime.utcnow()
    rij = db.query(SALead).filter(
        SALead.company_id == p.company_id, SALead.status == "verstuurd", SALead.variant.in_(["A", "B"]),
        SALead.herinnerd_op.is_(None), SALead.created_at <= nu - timedelta(days=HERINNER_NA_DAGEN),
        SALead.created_at >= nu - timedelta(days=HERINNER_TOT_DAGEN)).order_by(SALead.created_at).all()
    gedaan = 0
    for x in rij:
        if gedaan >= maximaal:
            break
        if _hoort_bij(x.email, reageerde) or x.email.lower() in mislukt:
            continue
        taal = x.taal if x.taal in HERINNERING else "EN"
        tekst = (HERINNERING[taal].format(link=p.link, afzender=p.afzender)
                 + f"\n\n--\n{oc.AFMELD_ZIN[taal]}\n{oc.afmeld_link(p.smtp_user)}")
        x.herinnerd_op = nu         # eerst vastleggen: liever geen berichtje dan twee
        db.commit()
        ok, _ = verstuur(p.smtp_user, wachtwoord, p.afzender or p.smtp_user, x.email, f"Re: {x.onderwerp}", tekst,
                         server, poort, antwoord_op=x.bericht_id or None)
        gedaan += 1
        log(f"S&A herinnering {'verstuurd' if ok else 'mislukt'} – {x.domein} (brief {x.variant})")
    return gedaan


def meting(db, company_id, reageerde, mislukt, log):
    """Tussenstand per brief in het logboek (reacties kunnen ook automatische antwoorden zijn)."""
    for v in "AB":
        rij = db.query(SALead).filter(SALead.company_id == company_id, SALead.variant == v, SALead.status == "verstuurd").all()
        terug = [x.domein for x in rij if x.email.lower() in mislukt]
        reactie = [x.domein for x in rij if _hoort_bij(x.email, reageerde)]
        log(f"S&A meting brief {v}: {len(rij)} verstuurd, {len(terug)} niet aangekomen, {len(reactie)} reacties {reactie[:20]}")


def eigen_profiel_klaarzetten():
    """Zet het Search & Analyze-profiel van de beheerder klaar als dat nog leeg is (raakt niets aan wat er al staat)."""
    if not admin_email():
        return
    with SessionLocal() as db:
        c = db.query(Company).filter(Company.email == admin_email()).first()
        if not c:
            return
        p = db.query(SAProfiel).filter(SAProfiel.company_id == c.id).first()
        if not p:
            p = SAProfiel(company_id=c.id)
            db.add(p)
        sm = server_mail()
        oud = EIGEN_AANBOD.split(" De eerste 7 dagen")[0]
        if (p.aanbod or "").strip() == oud:
            p.aanbod = EIGEN_AANBOD  # oude standaardtekst (zonder proefweek) bijwerken; eigen tekst blijft staan
        if not (p.aanbod or "").strip():
            p.aanbod = EIGEN_AANBOD
            p.link = "https://shopreelsapp.com"
            p.afzender = "Marcel Zweers – ShopReels"
            p.landen = "US,UK,NL,BE"
            p.per_dag = 10
        if sm and not p.smtp_pass:
            p.smtp_user = sm[0]
            p.smtp_server = sm[2]
            p.smtp_port = sm[3]
        p.aan = True
        db.commit()
        print(f"S&A eigen profiel klaar (bedrijf {c.id}, proef={eigen_proef()}, pauze={eigen_pauze()}, servermail={'ja' if sm else 'nee'})", flush=True)


def _log(*args):
    """Meteen naar het logboek (zonder flush blijft het in de server hangen)."""
    print(*args, flush=True)


# ---------- één ronde ----------
_BEZIG = set()
_SLOT = threading.Lock()


def bezig(company_id) -> bool:
    return company_id in _BEZIG


def ronde(company_id, zoek=None, ai=None, verstuur=None, log=_log):
    """Eén ronde voor één klant. zoek/ai/verstuur kunnen voor tests vervangen worden."""
    with _SLOT:
        if company_id in _BEZIG:
            return
        _BEZIG.add(company_id)
    from ..verbruik import voor as _vv
    _vv(company_id, "search & analyze")
    try:
        with SessionLocal() as db:
            p = db.query(SAProfiel).filter(SAProfiel.company_id == company_id).first()
            eigen = is_eigen(company_id)
            sm = server_mail() if (eigen and p and not p.smtp_pass) else None
            if not p or not p.smtp_user or not (p.smtp_pass or sm) or not p.aanbod:
                return
            if eigen and eigen_pauze():
                log("S&A eigen ronde overgeslagen: pauze tot", os.environ.get("SA_EIGEN_PAUZE_TOT", "").strip() or EIGEN_PAUZE_TOT)
                return
            proef = eigen and eigen_proef()
            if eigen and not proef and not voorbeeldfilm("EN"):
                log("S&A eigen ronde overgeslagen: het voorbeeldfilmpje voor de nieuwe brief ontbreekt nog")
                return
            p.laatste_ronde = datetime.utcnow()
            p.melding = ""
            db.commit()
            bekend = db.query(SALead).filter(SALead.company_id == company_id, SALead.status != "proef").all()
            bekende_domeinen = {x.domein for x in bekend}
            bekende_adressen = {x.email for x in bekend}
            wachtwoord = sm[1] if sm else ontsleutel(p.smtp_pass)
            if eigen:
                # Ook wie de oude outreach-app al gemaild heeft (staat in de mailbox): nooit twee keer dezelfde winkel.
                adressen, domeinen, fout_mb = oc.bekende_contacten(p.smtp_user, wachtwoord)
                if fout_mb and not proef:
                    p.melding = "Mailbox niet te controleren, daarom vandaag niets verstuurd: " + str(fout_mb)[:200]
                    db.commit()
                    log("S&A eigen ronde gestopt:", p.melding)
                    return
                bekende_adressen |= set(adressen or [])
                bekende_domeinen |= set(domeinen or [])
            verstuur = verstuur or oc.verstuur_mail
            server, poort = (sm[2], sm[3]) if sm else (p.smtp_server, p.smtp_port)
            if eigen and not proef:
                reageerde, mislukt_adr, fout_r = oc.wie_reageerde(p.smtp_user, wachtwoord)
                if fout_r:
                    log("S&A herinneringen overgeslagen:", fout_r)
                else:
                    meting(db, company_id, reageerde, mislukt_adr, log)
                    herinneringen(db, p, wachtwoord, server, poort, verstuur, reageerde, mislukt_adr, p.per_dag or 10, log)
            landen = [x for x in (p.landen or "").split(",") if x in LANDEN] or ["NL", "BE"]
            aantal = max(1, min(MAX_PER_DAG, p.per_dag or MAX_PER_DAG))
            if proef:
                aantal = min(aantal, int(os.environ.get("SA_PROEF_AANTAL", "3") or 3))
            if zoek is None:
                lijst_bijwerken()
                leads, _, _, fout = oc.zoek_leads_shopifylijst(
                    max_leads=aantal, landen=tuple(landen), niche=p.niche or "",
                    bekende_adressen=bekende_adressen, bekende_domeinen=bekende_domeinen, log=log)
            else:
                leads, fout = zoek(aantal), None
            if fout:
                p.melding = fout
                db.commit()
                return
            for lead in leads[:aantal]:
                taal = lead.get("taal", "EN")
                variant = volgende_variant(db, company_id) if eigen and not proef else ""
                mail = schrijf_mail(lead, p, ai=ai, film=voorbeeldfilm(taal) if variant == "B" else "")
                if not mail:
                    continue
                onderwerp, tekst, rapport = mail
                if proef:
                    # Proef: de brief gaat naar Marcel zelf, met bovenaan voor welke winkel hij bedoeld is.
                    kop = (f"PROEF – deze brief is NIET naar de winkel gestuurd.\nWinkel: {lead.get('winkelnaam') or lead.get('domein')}"
                           f" – {lead.get('website', '')} – zou gaan naar: {lead['email']}\n\nWat de Speurder zag:\n{rapport}\n\n"
                           + "=" * 40 + "\n\n")
                    ok, melding = verstuur(p.smtp_user, wachtwoord, "Nocturo · Search & Analyze (proef)", admin_email(),
                                           f"[Proef] {onderwerp}", kop + tekst, server, poort, afmeldbaar=False)
                else:
                    extra = {}
                    if variant:
                        extra["bericht_id"] = make_msgid(domain=p.smtp_user.split("@")[-1])
                    ok, melding = verstuur(p.smtp_user, wachtwoord, p.afzender or p.smtp_user, lead["email"],
                                           onderwerp, tekst, server, poort, **extra)
                status = ("proef" if proef else "verstuurd") if ok else "mislukt"
                log(f"S&A bedrijf {company_id}: {status} – {lead.get('domein', '')} – {onderwerp}"
                    + (f" (brief {variant})" if variant else ""))
                bericht_id = extra.get("bericht_id", "") if not proef else ""
                db.add(SALead(company_id=company_id, domein=lead.get("domein", ""), email=lead["email"],
                              winkelnaam=lead.get("winkelnaam", ""), website=lead.get("website", ""),
                              land=lead.get("markt", ""), onderwerp=onderwerp, tekst=tekst, rapport=rapport,
                              variant=variant, taal=taal, bericht_id=bericht_id,
                              status=status, fout="" if ok else str(melding)[:300]))
                db.commit()
                if not ok and "auth" in str(melding).lower():
                    p.melding = "Inloggen bij je mail lukte niet. Kijk je e-mailadres en app-wachtwoord na."
                    db.commit()
                    break
    except Exception:
        traceback.print_exc()
    finally:
        _BEZIG.discard(company_id)


def ronde_op_achtergrond(company_id):
    threading.Thread(target=ronde, args=(company_id,), daemon=True).start()


def dagelijkse_ronde(actieve_ids):
    """Start voor elke klant met een actief abonnement de ronde van vandaag (één keer per dag, werkdagen)."""
    nu = datetime.utcnow()
    if nu.weekday() >= 5:
        return 0
    gestart = 0
    with SessionLocal() as db:
        for p in db.query(SAProfiel).filter(SAProfiel.aan == True).all():  # noqa: E712
            if p.company_id not in actieve_ids:
                continue
            if p.laatste_ronde and p.laatste_ronde.date() == nu.date():
                continue
            ronde_op_achtergrond(p.company_id)
            gestart += 1
    return gestart
