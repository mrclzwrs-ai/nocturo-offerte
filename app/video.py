import re
"""Nocturo Video Ads: dezelfde reclamefilmpjes als ShopReels, voor winkels zonder Shopify.

De klant vult een product in (naam, prijs, omschrijving, 1 tot 4 foto's). Claude schrijft
de voice-overtekst, Creatomate maakt het filmpje met het ShopReels-template v2.
Limiet: 15 filmpjes per kalendermaand met een abonnement, 3 proeffilmpjes zonder.
Nodig op de server: CREATOMATE_API_KEY (en ANTHROPIC_API_KEY, die Offerte al heeft).
"""
import json
import os
import random
import threading
import time
from datetime import datetime, timedelta

import requests

from .models import EigenStem, SessionLocal, Video

TEMPLATE_ID = os.environ.get("CREATOMATE_TEMPLATE_ID", "57d4692e-4428-4563-b410-93ab5a62b120")  # oude stijl
STIJLEN = {
    "foto": "210eac12-694a-4c54-a5f2-043a98dec42b",   # Foto vol
    "luxe": "0786ffbc-0b61-4330-86e2-f0c0c4b8a6f0",   # Luxe
    "licht": "9a180322-b407-4c63-bfb9-2281e98b5018",  # Strak licht
}
STANDAARD_STIJL = "foto"
# Extra stijlen (22 dec 2026), alleen via de eigen montagemachine: grote tekst in het begin en een eindscherm
# met logo of naam, aanbod en knop. Verkooptip, Zonnig kader, Grote woorden, Plakbriefje.
EXTRA_STIJLEN = ("tip", "kader", "groot", "plakker")
VOL_BEELD = {"foto", *EXTRA_STIJLEN}      # beeld vult het scherm: brede foto's bijsnijden rond het onderwerp
EIGEN_TEKST_MAX = 900
LOGOS = {"sell like a human": "sell-like-a-human", "verkopen blijft mensenwerk": "verkopen-blijft-mensenwerk"}


def stijlen() -> list[str]:
    """De stijlen die nu gekozen kunnen worden (de extra stijlen kan Creatomate niet maken)."""
    return [*STIJLEN, *(EXTRA_STIJLEN if montage_aan() else ())]


def slot_json(slotzin: str = "", regels=None, knop: str = "") -> str:
    """Eindscherm bewaren; leeg als er niets is ingevuld."""
    d = {"slotzin": " ".join((slotzin or "").split())[:300],
         "regels": [" ".join(str(r).split())[:90] for r in (regels or []) if str(r).strip()][:3],
         "knop": " ".join((knop or "").split())[:40]}
    return json.dumps(d, ensure_ascii=False) if any(d.values()) else ""


def _slot(v) -> dict:
    try:
        return json.loads(getattr(v, "slot", "") or "{}")
    except ValueError:
        return {}

PER_MAAND = 15
PROEF = 3
ECHT_KOST = 3          # een Echte video kost 3 filmpjes van het tegoed (afgesproken 27 nov 2026)
ECHT_MAX_WACHT = 20 * 60   # na 20 minuten zonder bewegend beeld geven we het op
_ACTIEF: set = set()       # Echte video's waar een achtergrondtaak zelf naar kijkt
_BEZIG: set = set()        # filmpjes waar nu een achtergrondtaak aan werkt (weg na een herstart)
HERSTART_WACHT = 20 * 60   # zo lang niets gebeurd en geen taak meer bezig: onderbroken

VOICE_IDS = {
    "nl": "tfweP7lGJyLeNV9dH1Rm", "en": "laTmoAT4stwoPzthxjZT", "de": "sa2Ndyhs1V7h8EXKT9mV",
    "fr": "LFo5X4P9PhYaOLBA9Hyh", "es": "FA1FBP9TKxnBiw45fHmS",
}
# Extra stemmen (27 nov 2026): standaard ElevenLabs-stemmen die alle talen spreken.
# Leeg = de moedertaalstem per taal hierboven.
STEMMEN = {"man": "pNInz6obpgDQGcFmaJgB",    # Adam: zware mannenstem
           "jong": "TX3LPaxmHKxFdv7VOQHJ",   # Liam: jonge, heldere mannenstem
           "vrouw": "21m00Tcm4TlvDq8ikWAM"}
# Eigen stem (13 dec 2026): de klant levert één opname aan; "eigen" in Video.stem.
# Aan met EIGEN_STEM_AAN=1, en alleen via de eigen montagemachine (Creatomate kan geen stem klonen).
EIGEN = "eigen"
EIGEN_MAX = 10 * 1024 * 1024
EIGEN_MIN = 20 * 1024


def eigen_stem_aan() -> bool:
    return os.environ.get("EIGEN_STEM_AAN", "") == "1" and montage_aan()


def _stem_handtekening(company_id: int, tot: int) -> str:
    import hmac as _h, hashlib as _hl
    return _h.new(os.environ.get("MONTAGE_SECRET", "").encode(), f"stem:{company_id}:{tot}".encode(), _hl.sha256).hexdigest()


def stemopname_link(base_url: str, company_id: int) -> str:
    """Korte, ondertekende link (30 minuten) waarmee alleen de montagemachine de opname ophaalt."""
    tot = int(time.time()) + 30 * 60
    return f"{base_url}/stemopname/{company_id}.{tot}.{_stem_handtekening(company_id, tot)}"


def stemopname_bedrijf(stuk: str) -> int | None:
    import hmac as _h
    m = re.fullmatch(r"(\d+)\.(\d+)\.([a-f0-9]{64})", stuk or "")
    if not m or not os.environ.get("MONTAGE_SECRET"):
        return None
    cid, tot = int(m.group(1)), int(m.group(2))
    if tot < time.time():
        return None
    return cid if _h.compare_digest(m.group(3), _stem_handtekening(cid, tot)) else None


KLOON_DAGEN = 14


def _nieuwe_kloon_naam(company_id: int) -> str:
    return f"nrclone-nk-{company_id}-{int(time.time() * 1000)}"


def verwijder_klonen(namen: list[str]) -> None:
    """Vraag de montagemachine om klonen bij ElevenLabs te verwijderen (op naam)."""
    namen = [n for n in namen if n and n.startswith("nrclone-")]
    if not namen or not montage_aan():
        return
    try:
        r = requests.post("https://api.render.com/v1/flow-runs", timeout=60,
                          headers={"Authorization": f"Bearer {os.environ['RENDER_MONTAGE_API_KEY']}",
                                   "Content-Type": "application/json"},
                          json={"flow": "shopreels-montage/removeVoices", "input": [{"names": namen}]})
        if r.status_code >= 300:
            print(f"Klonen verwijderen mislukt {r.status_code}: {r.text[:200]}")
    except Exception as ex:
        print(f"Klonen verwijderen mislukt: {ex}")


def gebruik_kloon(company_id: int) -> str:
    """Naam van de kloon voor dit bedrijf (blijft gelijk zolang de opname gelijk blijft) en 'nu gebruikt'."""
    with SessionLocal() as db:
        rij = db.query(EigenStem).filter(EigenStem.company_id == company_id).first()
        if not rij:
            return ""
        if not rij.kloon_naam:
            rij.kloon_naam = _nieuwe_kloon_naam(company_id)
        rij.kloon_gebruikt = datetime.utcnow()
        db.commit()
        return rij.kloon_naam


def ruim_klonen_op() -> int:
    """Klonen die 14 dagen niet gebruikt zijn gaan weg bij ElevenLabs (de opname blijft bij ons)."""
    grens = datetime.utcnow() - timedelta(days=KLOON_DAGEN)
    with SessionLocal() as db:
        rijen = db.query(EigenStem).filter(EigenStem.kloon_naam.isnot(None), EigenStem.kloon_gebruikt.isnot(None),
                                           EigenStem.kloon_gebruikt < grens).all()
        if not rijen:
            return 0
        verwijder_klonen([r.kloon_naam for r in rijen])
        for r in rijen:
            r.kloon_gebruikt = None
        db.commit()
        return len(rijen)


def start_kloon_opruimer():
    import threading

    def loop():
        time.sleep(120)
        while True:
            try:
                n = ruim_klonen_op()
                if n:
                    print(f"{n} ongebruikte stemkloon/klonen verwijderd")
            except Exception as ex:
                print(f"Klonen opruimen mislukt: {ex}")
            time.sleep(6 * 3600)
    threading.Thread(target=loop, daemon=True, name="kloon-opruimer").start()


CTA = {"nl": "Bestel nu bij ", "en": "Shop now at ", "de": "Jetzt bestellen bei ",
       "fr": "Commandez sur ", "es": "Pide ahora en "}
SLOGANS = ["Op is op!", "Wacht niet te lang!", "Mis het niet!", "Snel zijn is de boodschap!", "Gun jezelf iets moois!",
           "Haal hem nu in huis!", "Zo gepiept, zo besteld!"]
# Voor diensten (reading, behandeling, cursus, reparatie...): niets dat 'op' kan raken
DIENST_SLOGANS = ["Boek vandaag nog!", "Wacht niet te lang!", "Maak nu je afspraak!", "Gun jezelf dit moment!"]
CTA_MERK = {"nl": "Ontdek ", "en": "Discover ", "de": "Entdecke ", "fr": "Découvrez ", "es": "Descubre "}
CTA_DIENST = {"nl": "Boek nu bij ", "en": "Book now at ", "de": "Jetzt buchen bei ",
              "fr": "Réservez chez ", "es": "Reserva ya en "}
NOODTEKST = {
    "nl": "{title}. En dat voor een scherpe prijs. Bestel nu bij ons. Mis het niet!",
    "en": "{title}. And all for a great price. Order now from us. Don't miss out!",
    "de": "{title}. Und das zu einem starken Preis. Jetzt bei uns bestellen. Nicht verpassen!",
    "fr": "{title}. Et le tout à un prix imbattable. Commandez chez nous. Ne le manquez pas !",
    "es": "{title}. Y todo a un precio genial. Pídelo ya con nosotros. ¡No te lo pierdas!",
}
# Eigen achtergrondmuziek (gemaakt met Suno Pro), staat in app/static/muziek/.
# sfeer = sleutel voor de tekst in kantoor.py, stijlen = bij welke stijl het kantoor hem zelf mag kiezen.
MUZIEK = [
    {"key": "ascent-in-gold", "titel": "Ascent in Gold", "sfeer": "stoer_duur", "stijlen": ["luxe", "foto"]},
    {"key": "cool-and-confident-1", "titel": "Cool and Confident", "sfeer": "stoer_energiek", "stijlen": ["foto"]},
    {"key": "cool-and-confident-2", "titel": "Cool and Confident II", "sfeer": "stoer_energiek", "stijlen": ["foto"]},
    {"key": "fresh-start-1", "titel": "Fresh Start", "sfeer": "fris_vrolijk", "stijlen": ["licht"]},
    {"key": "fresh-start-2", "titel": "Fresh Start II", "sfeer": "fris_vrolijk", "stijlen": ["licht", "foto"]},
    {"key": "cozy-afternoon-1", "titel": "Cozy Afternoon", "sfeer": "rustig_warm", "stijlen": ["licht", "luxe"]},
    {"key": "cozy-afternoon-2", "titel": "Cozy Afternoon II", "sfeer": "rustig_warm", "stijlen": ["licht", "luxe"]},
    {"key": "inner-peace-1", "titel": "Inner Peace", "sfeer": "spiritueel", "stijlen": []},
    {"key": "inner-peace-2", "titel": "Inner Peace II", "sfeer": "spiritueel", "stijlen": []},
    {"key": "bansuri-meditation-1", "titel": "Bansuri Meditation", "sfeer": "spiritueel", "stijlen": []},
    {"key": "bansuri-meditation-2", "titel": "Bansuri Meditation II", "sfeer": "spiritueel", "stijlen": []},
    # nieuwe reeks (Suno, dec 2026)
    {"key": "golden-night", "titel": "Golden Night", "sfeer": "elegant", "stijlen": ["luxe"]},
    {"key": "velvet-hour", "titel": "Velvet Hour", "sfeer": "elegant", "stijlen": ["luxe", "licht"]},
    {"key": "blue-lounge", "titel": "Blue Lounge", "sfeer": "jazzy", "stijlen": ["luxe"]},
    {"key": "morning-kitchen", "titel": "Morning Kitchen", "sfeer": "fris_vrolijk", "stijlen": ["licht", "foto"]},
    {"key": "sunny-deck", "titel": "Sunny Deck", "sfeer": "zomers", "stijlen": ["licht", "foto"]},
    {"key": "funk-street", "titel": "Funk Street", "sfeer": "funky", "stijlen": ["foto"]},
    {"key": "night-drive", "titel": "Night Drive", "sfeer": "stoer_energiek", "stijlen": ["foto"]},
    # druk: het kantoor kiest deze nooit zelf (te druk onder een stem); de klant mag ze wel aanklikken
    {"key": "gold-brass", "titel": "Gold Brass", "sfeer": "druk", "stijlen": [], "druk": True},
    {"key": "full-sprint", "titel": "Full Sprint", "sfeer": "druk", "stijlen": [], "druk": True},
]
MUZIEK_KEYS = {m["key"] for m in MUZIEK}


def kies_muziek(gekozen: str, stijl: str) -> str:
    """Sleutel van het muziekje: de keuze van de klant, anders een passend muziekje bij de stijl."""
    if gekozen in MUZIEK_KEYS:
        return gekozen
    passend = [m["key"] for m in MUZIEK if stijl in m["stijlen"]] or [m["key"] for m in MUZIEK if not m.get("druk")]
    return random.choice(passend)


# Eigen montagemachine (Render Workflow "shopreels-montage"), vervangt Creatomate (dec 2026).
# Aan met MONTAGE_AAN=1 plus RENDER_MONTAGE_API_KEY en MONTAGE_SECRET; uit = weer Creatomate.
MONTAGE_FLOW = "shopreels-montage/renderReel"
MONTAGE_MAX_WACHT = 20 * 60
MUZIEK_VOLUME = 0.3
# Wordt door main.py ingevuld: is dit bedrijf nog in de proef (Video Ads niet betaald)? Dan een watermerk.
is_proef = lambda company_id: False   # muziek onder de stem (1 = vol)


def montage_aan() -> bool:
    return (os.environ.get("MONTAGE_AAN", "") == "1" and bool(os.environ.get("RENDER_MONTAGE_API_KEY"))
            and bool(os.environ.get("MONTAGE_SECRET")))


def klaar() -> bool:
    return montage_aan() or bool(os.environ.get("CREATOMATE_API_KEY"))


def _telling(q) -> int:
    """Een gewoon filmpje telt 1, een Echte video telt ECHT_KOST."""
    return sum(ECHT_KOST if getattr(v, "echt", False) else 1 for v in q.all())


def gebruikt_deze_maand(db, company_id) -> int:
    nu = datetime.utcnow()
    begin = datetime(nu.year, nu.month, 1)
    return _telling(db.query(Video).filter(Video.company_id == company_id, Video.created_at >= begin,
                                           Video.status != "failed"))


def gebruikt_totaal(db, company_id) -> int:
    return _telling(db.query(Video).filter(Video.company_id == company_id, Video.status != "failed"))


def extra_deze_maand(db, company_id) -> int:
    from .models import VideoExtra
    maand = datetime.utcnow().strftime("%Y-%m")
    return sum(x.aantal or 0 for x in db.query(VideoExtra).filter(VideoExtra.company_id == company_id,
                                                                   VideoExtra.maand == maand).all())


def tegoed(db, company_id, actief: bool, plus: bool = False, per_maand: int | None = None) -> tuple[int, int]:
    """(nog over, limiet). per_maand = het aantal van de maat (Basis/Plus/Pro); anders de oude regeling
    (Plus = 40 per maand). Bijgekochte pakketten tellen deze maand mee."""
    if actief:
        limiet = (per_maand or (40 if plus else PER_MAAND)) + extra_deze_maand(db, company_id)
        return max(0, limiet - gebruikt_deze_maand(db, company_id)), limiet
    return max(0, PROEF - gebruikt_totaal(db, company_id)), PROEF


def prijs_tekst(p: float) -> str:
    return f"€ {(p or 0):.2f}".replace(".", ",")


def lengte_voor(description: str) -> tuple[int, int]:
    """Hoe meer de klant vertelt, hoe langer de stem mag praten: (seconden, woorden)."""
    n = len((description or "").split())
    if n < 15:
        return 14, 35
    if n < 45:
        return 22, 55
    return 30, 75


def schrijf_voiceover(title, description, lang, fotos=None, met_prijs=True, lengte=None, met_clip=False, met_site=False) -> tuple[str, str]:
    """Geeft (tekst, soort) met soort = product / dienst / merk.
    lengte = vaste lengte in seconden (bij een eigen filmpje: de stem praat dan de hele film mee)."""
    from .ai import _client, MODEL
    slogan = random.choice(SLOGANS)
    dienst_slogan = random.choice(DIENST_SLOGANS)
    # afwisseling (Marcel, 3 dec 2026): elk filmpje anders, nooit steeds hetzelfde riedeltje
    opening = random.choice([
        "Open met een herkenbare vraag aan de kijker.",
        "Open met een korte, verrassende stelling.",
        "Open met een klein moment uit het dagelijks leven waarin dit product of deze dienst past.",
        "Open met wat de kijker voelt of ziet als hij het product voor het eerst bekijkt.",
    ])
    website_slot = met_site and random.random() < 1 / 3
    if lengte:
        sec = int(lengte)
        woorden = int(sec * 2.3)
        maat = (f"Schrijf een enthousiaste voice-overtekst voor een verkoopvideo van ongeveer {sec} seconden "
                f"(ongeveer {woorden} woorden, niet minder dan {int(woorden * 0.85)}) over dit product. De stem moet de hele film meepraten.")
    else:
        sec, woorden = lengte_voor(description)
        maat = (f"Schrijf een enthousiaste voice-overtekst voor een verkoopvideo van maximaal {sec} seconden (maximaal {woorden} woorden) over dit product. "
                "Gebruik de ruimte alleen als de omschrijving genoeg echte informatie geeft; is er weinig informatie, houd de tekst dan kort.")
    prompt = f"""{maat}
Taal van de tekst: {lang} (nl = Nederlands, en = Engels, de = Duits, fr = Frans, es = Spaans).
Product: {title}
Omschrijving: {description}
Slotkreet bij een product: {slogan}
Slotkreet bij een dienst: {dienst_slogan}

Bepaal eerst wat het is:
- PRODUCT: iets dat je koopt en meeneemt, kan uitverkocht raken;
- DIENST: iets dat iemand voor je doet of een afspraak (reading, behandeling, les, cursus, reparatie, advies, knipbeurt);
- MERK: het filmpje stelt een bedrijf, maker of plek voor (naamsbekendheid, kunst, ambacht, verhaal), zonder één product te verkopen.
Zet op de allereerste regel alleen het woord PRODUCT, DIENST of MERK. Daaronder de voice-overtekst.
{"De foto's die in het filmpje te zien zijn, zitten bij dit bericht. Vertel ALLEEN over wat op deze foto's te zien is (in de volgorde van de foto's), aangevuld met de omschrijving. Noem niets wat niet in beeld komt." if fotos else ""}
{"Het eerste beeld is een stilstaand moment uit het eigen filmpje van de klant; dat filmpje is de openingsscène en duurt het langst. Begin de tekst daarover." if met_clip else ""}

Regels:
1. Noem GEEN prijs en GEEN getallen of bedragen. {"De prijs staat al in beeld; zeg bij een PRODUCT eventueel iets als 'en dat voor een scherpe prijs' in de taal van de tekst." if met_prijs else "Er is geen prijs: zeg dus ook niets over een scherpe prijs."} Bij MERK nooit iets over prijs.
2. Gebruik alleen eigenschappen die in de productnaam of omschrijving staan. Verzin geen eigenschappen, beloftes over levering, garantie of kortingen.
3. Geen emoji's, geen hashtags, geen aanhalingstekens en geen gedachtestreepjes.
4. {"Eindig dit keer met een uitnodiging om onze website te bezoeken (zoals 'Kijk snel op onze website' of in het Engels 'Visit our website'), alsof het bedrijf zelf praat." if website_slot else "Eindig met een korte oproep: bestellen (product), boeken (dienst) of, bij MERK, volgen, kijken of langskomen (nooit bestellen), alsof het bedrijf zelf praat."} Noem NOOIT de naam van de winkel of het webadres, maar zeg 'bij ons' of 'onze website' in de taal van de tekst. Zeg nooit 'link in bio'.
6. {opening} Varieer je woorden: begin niet met standaardzinnen als 'Ben je op zoek naar'.
5. Sluit bij PRODUCT of DIENST af met de slotkreet die bij het soort hoort; bij MERK geen slotkreet maar een warme uitnodiging. Zeg bij een dienst nooit iets als 'op is op' of 'zolang de voorraad strekt'; is de tekst niet Nederlands, vertaal de kreet dan naar een natuurlijke kreet in die taal.
Geef alleen de tekst terug."""
    from .methode import met_methode
    systeem = met_methode("Je schrijft korte voice-overteksten voor reclamefilmpjes. De regels in de opdracht gaan altijd voor.",
                          "open met een herkenbare situatie of vraag die de kijker raakt (de eerste seconden zijn de voordeur), vertaal eigenschappen naar wat ze de kijker opleveren, en eindig met één duidelijke oproep.")
    client = _client()
    inhoud = [{"type": "text", "text": prompt}]
    import base64
    for mime, data in (fotos or [])[:4]:
        klein = _klein(data)   # meestal omgezet naar JPEG: de soort dus opnieuw bepalen
        inhoud.append({"type": "image", "source": {"type": "base64", "media_type": _soort_beeld(klein, mime),
                                                    "data": base64.b64encode(klein).decode()}})
    for poging in (1, 2):
        msg = client.messages.create(model=MODEL, max_tokens=2000, system=systeem,
                                     messages=[{"role": "user", "content": inhoud}])
        tekst = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        if tekst:
            eerste, _, rest = tekst.partition("\n")
            soort = eerste.strip().strip(".:").upper()
            if soort in ("PRODUCT", "DIENST", "MERK") and rest.strip():
                return rest.strip(), soort.lower()
            return tekst, "product"
        soorten = [getattr(b, "type", "?") for b in msg.content]
        print(f"Voice-over leeg (poging {poging}): stop_reason={getattr(msg, 'stop_reason', '?')}, "
              f"blokken={soorten}, model={MODEL}")
    # Noodtekst, zodat de klant altijd een filmpje krijgt (alleen de productnaam, niets verzonnen).
    print("Voice-over: noodtekst gebruikt")
    return NOODTEKST.get(lang, NOODTEKST["nl"]).format(title=title), "product"


def _soort_beeld(data: bytes, gok: str = "") -> str:
    """Het echte soort plaatje, aan de eerste bytes te zien (de opgegeven soort klopt niet altijd)."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return gok if gok in ("image/jpeg", "image/png", "image/webp", "image/gif") else "image/jpeg"


def _klein(data: bytes) -> bytes:
    """Foto verkleinen voor Claude (sneller en goedkoper)."""
    from io import BytesIO
    from PIL import Image, ImageOps
    try:
        im = ImageOps.exif_transpose(Image.open(BytesIO(data))).convert("RGB")
        im.thumbnail((800, 800))
        out = BytesIO()
        im.save(out, "JPEG", quality=80)
        return out.getvalue()
    except Exception:
        return data


def _open_rechtop(data: bytes):
    """Opent een foto en zet hem rechtop (iPhone/iPad bewaren de draai apart). Geeft (beeld, was_gedraaid)."""
    from io import BytesIO
    from PIL import Image, ImageOps
    ruw = Image.open(BytesIO(data))
    draai = (ruw.getexif() or {}).get(0x0112, 1) not in (None, 1)
    return ImageOps.exif_transpose(ruw).convert("RGB"), draai


def _jpeg(im, q=90) -> bytes:
    from io import BytesIO
    out = BytesIO()
    im.save(out, "JPEG", quality=q)
    return out.getvalue()


def onderwerpen(beelden: list) -> list:
    """Claude kijkt naar elk beeld: is het een gewone foto (dan bijsnijden rond het onderwerp) of een logo/tekst
    (dan heel laten)? En waar staat het belangrijkste (gezicht, anders het product)? Geeft per beeld
    {"soort": "foto"|"tekst", "x": 0-100, "y": 0-100}. Bij twijfel: foto, midden."""
    std = [{"soort": "foto", "x": 50, "y": 40} for _ in beelden]
    if not beelden:
        return std
    try:
        import base64
        from .ai import _client, MODEL
        inhoud = [{"type": "text", "text": (
            f"Hier zijn {len(beelden)} beelden voor een staand reclamefilmpje (9:16). Geef voor elk beeld, in dezelfde volgorde:\n"
            "- soort: \"tekst\" als het een logo, flyer, screenshot of beeld met belangrijke tekst is waar niets van af mag; anders \"foto\".\n"
            "- x en y: waar het belangrijkste onderwerp staat, in procenten van links en van boven (0-100). "
            "Staat er een persoon op, neem dan het gezicht. Anders het product of het belangrijkste ding.\n"
            "Antwoord ALLEEN met een JSON-lijst, bijvoorbeeld: [{\"soort\":\"foto\",\"x\":42,\"y\":30}]")}]
        for mime, data in beelden:
            klein = _klein(data)
            inhoud.append({"type": "image", "source": {"type": "base64", "media_type": _soort_beeld(klein, mime),
                                                        "data": base64.b64encode(klein).decode()}})
        msg = _client().messages.create(model=MODEL, max_tokens=800, messages=[{"role": "user", "content": inhoud}])
        tekst = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        lijst = json.loads(tekst[tekst.index("["): tekst.rindex("]") + 1])
        uit = []
        for k, std_i in zip(list(lijst) + [None] * len(beelden), std):
            if not isinstance(k, dict):
                uit.append(std_i)
                continue
            x = min(100.0, max(0.0, float(k.get("x", 50))))
            y = min(100.0, max(0.0, float(k.get("y", 40))))
            uit.append({"soort": "tekst" if str(k.get("soort", "")).lower() == "tekst" else "foto", "x": x, "y": y})
        return uit[:len(beelden)]
    except Exception as ex:
        print("Onderwerp bepalen mislukt, midden gebruikt:", ex)
        return std


def foto_klaarmaken(data: bytes, vol_beeld: bool, info: dict | None = None):
    """Maakt een foto klaar voor het staande filmpje. Geeft nieuwe jpeg-bytes, of None als hij zo goed is.
    - Altijd: rechtop zetten (iPhone/iPad).
    - Stijl Foto vol (beeldvullend) en de foto is breder dan 3:4:
        gewone foto -> staand bijsnijden rond het onderwerp (gezicht/product), scherp en schermvullend;
        logo/tekst  -> de hele foto op een rustige effen achtergrond (niets afsnijden, geen wazige kopie).
    - Stijl Luxe / Strak licht: die zetten de foto zelf heel in een kader, dus alleen rechtop zetten."""
    try:
        im, draai = _open_rechtop(data)
    except Exception:
        return None
    w, h = im.size
    if not w or not h:
        return None
    if not vol_beeld or w / h <= 0.75:
        # grote telefoonfoto's (12-48 megapixel) altijd verkleinen: anders loopt de montagemachine
        # vol (geheugen) en zie je op een telefoonscherm toch geen verschil
        if not draai and w <= 1600 and h <= 2400:
            return None
        im.thumbnail((1600, 2400))
        return _jpeg(im)
    info = info or {"soort": "foto", "x": 50, "y": 40}
    W, H = 1080, 1920
    if info.get("soort") == "tekst":
        from PIL import Image
        bg = Image.new("RGB", (W, H), (17, 17, 17))
        s_fg = min(W * 0.9 / w, H * 0.44 / h)  # tot net boven de titel
        fg = im.resize((max(1, int(w * s_fg)), max(1, int(h * s_fg))))
        bg.paste(fg, ((W - fg.width) // 2, max(0, int(H * 0.30) - fg.height // 2)))
        return _jpeg(bg)
    # staand uitsnijden: volle hoogte, breedte 9/16 daarvan, rond het onderwerp
    cw = h * 9 / 16
    links = min(max(info.get("x", 50) / 100 * w - cw / 2, 0), w - cw)
    uit = im.crop((int(links), 0, int(links + cw), h)).resize((W, H))
    return _jpeg(uit)


def staand_maken(data: bytes):
    """Oude naam: alleen rechtop zetten / logo heel laten (zonder bijsnijden-informatie)."""
    return foto_klaarmaken(data, True, {"soort": "tekst"})


def beweging_prompts(title: str, description: str, fotos: list, wens: str = "") -> list:
    """Echte video: Claude bekijkt elke foto en bedenkt welke beweging bij dit product past.
    fotos = lijst van (mime, bytes). Geeft per foto een Engelse opdracht voor Kling; bij een fout de vaste opdracht."""
    import base64
    from . import kling as KL
    uit = []
    try:
        from .ai import _client, MODEL
        client = _client()
    except Exception as ex:
        print("Beweging: geen Claude:", ex)
        return [KL.PROMPT_ECHT for _ in fotos]
    vraag = f"""This photo will be turned into a 5-second cinematic product video (image-to-video AI).
Product: {title}
Description: {description}

{"The shop owner described the motion they want (any language): " + wens + chr(10) + "Follow this wish as closely as possible for this photo; translate it into a clear English instruction. Only if the wish clearly does not fit this photo, choose motion in the same spirit." + chr(10) if wens else ""}
Write ONE short English instruction (max 60 words) describing natural, eye-catching motion that fits THIS product in THIS photo.
Think of what would really move: steam rising from a hot drink, liquid gently shimmering or pouring, spices or crumbs softly falling,
fabric moving in a light breeze, water droplets, sparkles on jewellery, leaves swaying, light sweeping over metal or glass.
Rules: the product itself must stay exactly the same shape, colour, text and logo. The camera stays in front of the product
and moves only slowly (gentle push-in or slight slide). No rotating or turning the product, no text.
{"People or figures may move only if the shop owner asked for it or they are already in the photo." if wens else "No people, no hands."}
Return only the instruction."""
    for mime, data in fotos:
        try:
            msg = client.messages.create(model=MODEL, max_tokens=600, messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": _soort_beeld(data, mime),
                                             "data": base64.b64encode(data).decode()}},
                {"type": "text", "text": vraag}]}])
            tekst = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
            slot = " The product stays exactly the same; no rotation, no text." if wens else " The product stays exactly the same; no rotation, no people, no text."
            uit.append((tekst[:700] + slot) if tekst else KL.PROMPT_ECHT)
        except Exception as ex:
            print("Beweging bedenken mislukt:", ex)
            uit.append(KL.PROMPT_ECHT)
    return uit


def _modificaties(v, bronnen: list, base_url: str, shop_name: str, website: str, lang: str, dienst: bool) -> dict:
    b1 = bronnen[0]
    b2 = bronnen[1] if len(bronnen) > 1 else b1
    b3 = bronnen[2] if len(bronnen) > 2 else b2
    b4 = bronnen[3] if len(bronnen) > 3 else b3
    return {
        "title.text": v.title, "price.text": prijs_tekst(v.price), "price.visible": bool(v.price),
        "product_image.source": b1, "image_2.source": b2, "image_3.source": b3, "image_4.source": b4,
        "voiceover_audio.source": v.voiceover,
        "voiceover_audio.provider": f"elevenlabs model_id=eleven_turbo_v2_5 voice_id={STEMMEN.get(getattr(v, 'stem', '') or '', VOICE_IDS[lang])} language_code={lang}",
        "website.text": re.sub(r"^https?://(www\.)?", "", (website or shop_name)).rstrip("/"), "cta.text": _cta_tekst(lang, dienst, _onderaan(v, shop_name, website)),
        "music.source": f"{base_url}/static/muziek/{kies_muziek(getattr(v, 'muziek', '') or '', getattr(v, 'stijl', '') or STANDAARD_STIJL)}.mp3"}


CLIP_MAX = 30          # eigen filmpje: hoogstens 30 seconden
CLIP_FOTOS = 3         # met een eigen filmpje: hoogstens 3 foto's erbij
CLIP_DOEL = 60         # met een eigen filmpje wordt het geheel ongeveer een minuut
CLIP_MAP = "/tmp/nocturo-clips"


def clip_lengte_doel(clip_sec: float, n_fotos: int) -> int:
    """Hoe lang de stem praat (= hoe lang de film duurt) bij een eigen filmpje."""
    return int(min(CLIP_DOEL, max(clip_sec + 9 * n_fotos, clip_sec + 4, 15)))


_CLIP_SLOT = threading.Lock()   # eigen filmpjes één voor één verwerken (weinig geheugen)


def clip_verwerken(pad: str, vol_beeld: bool):
    with _CLIP_SLOT:
        return _clip_verwerken(pad, vol_beeld)


def _clip_verwerken(pad: str, vol_beeld: bool):
    """Maakt het eigen filmpje klein en klaar voor de montage: hoogstens 30 sec, zonder eigen geluid, mp4.
    vol_beeld (stijl Foto vol): een liggend filmpje wordt staand met een wazige achtergrond, zodat er niets
    wordt afgesneden. Geeft (mp4-bytes, seconden, jpeg van een beeld uit het midden)."""
    import subprocess
    import tempfile
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=width,height:stream_tags=rotate:stream_side_data=rotation:format=duration",
                           "-of", "json", pad], capture_output=True, text=True, timeout=60)
    d = json.loads(info.stdout or "{}")
    st = (d.get("streams") or [{}])[0]
    w, h = int(st.get("width") or 0), int(st.get("height") or 0)
    rot = 0
    try:
        rot = int(float((st.get("tags") or {}).get("rotate") or 0))
    except ValueError:
        pass
    for sd in st.get("side_data_list") or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    if abs(rot) in (90, 270):
        w, h = h, w
    if not w or not h:
        raise RuntimeError("CLIP_FORMAAT: eigen filmpje kon niet gelezen worden")
    duur = min(float((d.get("format") or {}).get("duration") or 0) or CLIP_MAX, CLIP_MAX)
    if vol_beeld and w / h > 0.75:
        # waar staat het onderwerp? (beeld uit het midden van het filmpje)
        midden = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{duur / 2:.2f}", "-i", pad, "-frames:v", "1",
                                 "-f", "image2", "-c:v", "mjpeg", "-q:v", "4", "-"], capture_output=True, timeout=120).stdout
        info = onderwerpen([("image/jpeg", midden)])[0] if midden else {"soort": "foto", "x": 50}
        if info.get("soort") == "tekst":
            filt = ("color=c=0x111111:s=1080x1920:r=30[bg];[0:v]scale=972:845:force_original_aspect_ratio=decrease[fg];"
                    "[bg][fg]overlay=(W-w)/2:max(0\\,H*0.30-h/2):shortest=1,format=yuv420p[v]")
        else:
            cw = h * 9 / 16
            links = int(min(max(info.get("x", 50) / 100 * w - cw / 2, 0), w - cw))
            filt = (f"[0:v]crop={int(cw) // 2 * 2}:{h // 2 * 2}:{links}:0,scale=1080:1920,setsar=1,fps=30,format=yuv420p[v]")
    else:
        filt = ("[0:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
                "scale=trunc(iw/2)*2:trunc(ih/2)*2,fps=30,format=yuv420p[v]")
    os.makedirs(CLIP_MAP, exist_ok=True)
    uit = tempfile.mktemp(suffix=".mp4", dir=CLIP_MAP)
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-threads", "1", "-i", pad, "-t", f"{duur:.2f}", "-filter_complex", filt,
                            "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-threads", "2",
                            "-movflags", "+faststart", uit], capture_output=True, text=True, timeout=900)
        if r.returncode != 0 or not os.path.exists(uit):
            raise RuntimeError("CLIP_FORMAAT: eigen filmpje omzetten mislukt: " + (r.stderr or "")[-300:])
        mp4 = open(uit, "rb").read()
        beeld = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{duur / 2:.2f}", "-i", uit, "-frames:v", "1",
                                "-f", "image2", "-c:v", "mjpeg", "-q:v", "4", "-"], capture_output=True, timeout=60).stdout
        return mp4, round(duur, 2), beeld
    finally:
        for f in (uit,):
            try:
                os.remove(f)
            except OSError:
                pass


def _clip_bron(template_id: str, clip_url: str, clip_sec: float, fotos: list) -> dict:
    """Sjabloon met het eigen filmpje als eerste scène (vaste lengte, zonder geluid); de foto's verdelen
    de rest van de tijd. Lege fotovakken gaan eruit, zodat er niets dubbel in beeld komt."""
    r = requests.get(f"https://api.creatomate.com/v1/templates/{template_id}", headers=_kop(), timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"Creatomate sjabloon {r.status_code}: {r.text[:200]}")
    bron = r.json().get("source") or {}
    vakken = ["image_2", "image_3", "image_4"]

    def zoek(els):
        for e in els or []:
            if e.get("type") == "composition" and any(x.get("name") == "product_image" for x in e.get("elements") or []):
                return e
            if e.get("type") == "composition":
                g = zoek(e.get("elements"))
                if g:
                    return g
        return None
    slides = zoek(bron.get("elements"))
    if not slides:
        raise RuntimeError("Sjabloon heeft geen fotovakken")
    nieuw = []
    for e in slides["elements"]:
        if e.get("name") == "product_image":
            e["type"], e["source"], e["volume"] = "video", clip_url, "0%"
            e.pop("dynamic", None)
            e["animations"] = [a for a in e.get("animations", []) if a.get("type") != "scale"]
            if fotos:
                e["duration"], e["loop"] = clip_sec, False
            else:
                e["loop"] = True          # alleen het filmpje: dat vult de hele film
            nieuw.append(e)
        elif e.get("name") in vakken:
            i = vakken.index(e["name"])
            if i < len(fotos):
                e["source"] = fotos[i]
                e.pop("dynamic", None)
                nieuw.append(e)
        else:
            nieuw.append(e)
    slides["elements"] = nieuw
    bron["output_format"] = "mp4"
    return bron


def _kop():
    return {"Authorization": f"Bearer {os.environ['CREATOMATE_API_KEY']}", "Content-Type": "application/json"}


def _video_bron(template_id: str) -> dict:
    """Haalt het sjabloon op en maakt van de vier foto-vakken video-vakken (voor Echte video)."""
    r = requests.get(f"https://api.creatomate.com/v1/templates/{template_id}", headers=_kop(), timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"Creatomate sjabloon {r.status_code}: {r.text[:200]}")
    bron = r.json().get("source") or {}

    def omzetten(els):
        for e in els or []:
            if e.get("type") == "composition":
                omzetten(e.get("elements"))
            elif e.get("type") == "image" and e.get("name") in ("product_image", "image_2", "image_3", "image_4"):
                e["type"], e["loop"], e["volume"] = "video", True, "0%"
                # het beeld beweegt zelf al; het langzame inzoomen van de foto's laten we weg
                e["animations"] = [a for a in e.get("animations", []) if a.get("type") != "scale"]
    omzetten(bron.get("elements"))
    bron["output_format"] = "mp4"
    return bron


def _kaal_web(adres: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", adres or "").rstrip("/")


def _onderaan(v, shop_name: str, website: str) -> str:
    """Wat er achter "Bestel nu bij" komt: de gekozen naam of website. Niets gekozen: de naam;
    was de naam ook leeg gelaten maar de website wel ingevuld, dan de website."""
    keus = getattr(v, "onderaan", "") or ""
    if keus in ("site", "auto-site") and website:
        return _kaal_web(website)
    return shop_name


def _cta_tekst(lang: str, dienst, shop_name: str) -> str:
    soort = dienst if isinstance(dienst, str) else ("dienst" if dienst else "product")
    return f"{({'dienst': CTA_DIENST, 'merk': CTA_MERK}.get(soort, CTA))[lang]}{shop_name}"


def _render_montage(v, bronnen: list, base_url: str, shop_name: str, website: str, dienst: bool):
    """Zet de eigen montagemachine aan voor dit filmpje; de film komt terug op /montage/klaar."""
    lang = v.lang if v.lang in VOICE_IDS else "nl"
    stijl = getattr(v, "stijl", None) or STANDAARD_STIJL
    if stijl not in STIJLEN and stijl not in EXTRA_STIJLEN:
        stijl = STANDAARD_STIJL
    slot = _slot(v)
    slotzin = slot.get("slotzin") or ""
    extra = stijl in EXTRA_STIJLEN
    if getattr(v, "clip", "") and not v.clip.startswith("/"):
        sec = float(v.clip_sec or CLIP_MAX)
        media = [{"url": f"{base_url}/media/{v.clip}", "type": "video", "seconds": sec, "loop": sec}]
        media += [{"url": u} for u in bronnen[:CLIP_FOTOS]]
    elif getattr(v, "echt", False):
        media = [{"url": u, "type": "video", "loop": 5} for u in bronnen[:4]]   # Kling-shots zijn 5 sec
    else:
        media = [{"url": u} for u in bronnen[:4]]
    job_id = f"v{v.id}-{int(time.time())}-{random.randint(1000, 9999)}"
    job = {
        "jobId": job_id,
        "callbackUrl": f"{base_url}/montage/klaar",
        "style": stijl,
        "title": v.title or "",
        "price": prijs_tekst(v.price) if v.price else "",
        "website": re.sub(r"^https?://(www\.)?", "", (website or shop_name)).rstrip("/"),
        "cta": _cta_tekst(lang, dienst, _onderaan(v, shop_name, website)),
        "media": media,
        "voice": {"text": v.voiceover if extra or not slotzin else f"{v.voiceover} {slotzin}",
                  **({"endText": slotzin} if extra and slotzin else {}),
                  "voiceId": STEMMEN.get(getattr(v, "stem", "") or "", VOICE_IDS[lang]),
                  "model": "eleven_multilingual_v2",
                  # eigen stem: de machine maakt een kloon uit de opname (blijft staan zolang hij gebruikt wordt)
                  **({"cloneFrom": stemopname_link(base_url, v.company_id), "cloneName": gebruik_kloon(v.company_id)}
                     if getattr(v, "stem", "") == EIGEN else {})},
        "music": f"{base_url}/static/muziek/{kies_muziek(getattr(v, 'muziek', '') or '', stijl)}.mp3",
        # 0.1 (de standaard van de machine) was onder de stem bijna niet te horen (3 dec 2026)
        "musicVolume": MUZIEK_VOLUME,
    }
    if extra:
        naam = (shop_name or "").strip()
        job["hook"] = v.title or ""
        job["end"] = {"logo": LOGOS.get(naam.lower(), ""), "name": naam, "lines": slot.get("regels") or [job["cta"]],
                      "button": slot.get("knop") or job["website"]}
    if is_proef(v.company_id):
        # proefperiode: klein "Made with Nocturo" met de uil in beeld (Marcel, 3 dec 2026); betalende klanten niet
        job["watermark"] = True
    r = requests.post("https://api.render.com/v1/flow-runs", timeout=60,
                      headers={"Authorization": f"Bearer {os.environ['RENDER_MONTAGE_API_KEY']}",
                               "Content-Type": "application/json"},
                      json={"flow": MONTAGE_FLOW, "input": [job], "idempotencyKey": job_id})
    if r.status_code >= 300:
        raise RuntimeError(f"Montagemachine {r.status_code}: {r.text[:200]}")
    v.render_id = "m:" + job_id
    print(f"Video {v.id}: montage gestart ({stijl}, {len(media)} beelden, muziek {job['music'].rsplit('/', 1)[-1]})")
    from .verbruik import noteer, STEM_PER_TEKEN, MONTAGE_PER_FILM
    tekens = len(v.voiceover or "") + len(slotzin)
    noteer("elevenlabs", "stem", company_id=v.company_id, tekens=tekens, usd=tekens * STEM_PER_TEKEN)
    noteer("montage", "montage", company_id=v.company_id, stuks=1, usd=MONTAGE_PER_FILM)


def montage_klaar(db, v, film: bytes, base_url: str):
    """De montagemachine stuurde de film terug: bewaren als media, met een plaatje als voorbeeld."""
    import subprocess
    import tempfile
    from .models import Media as _M
    mf = _M(company_id=v.company_id, mime="video/mp4", data=film)
    db.add(mf)
    db.flush()
    thumb = ""
    with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
        f.write(film)
        f.flush()
        beeld = subprocess.run(["ffmpeg", "-v", "error", "-ss", "3", "-i", f.name, "-frames:v", "1",
                                "-f", "image2", "-c:v", "mjpeg", "-q:v", "4", "-"], capture_output=True, timeout=60).stdout
    if beeld:
        mt = _M(company_id=v.company_id, mime="image/jpeg", data=beeld)
        db.add(mt)
        db.flush()
        thumb = f"{base_url}/media/{mt.token}"
    v.status, v.url, v.thumb, v.error = "completed", f"{base_url}/media/{mf.token}", thumb, ""
    if getattr(v, "clip", "") and not v.clip.startswith("/"):
        # het eigen filmpje zit nu in de film; onze kopie mag weg (opslag blijft klein)
        db.query(_M).filter(_M.token == v.clip).delete()
    db.commit()
    from .plaatsen import vooraf_maken
    vooraf_maken(v.id)


def _render(v, bronnen: list, base_url: str, shop_name: str, website: str, dienst: bool):
    """Stuurt het filmpje naar de montagemachine (of Creatomate) en bewaart het render-id."""
    if montage_aan():
        try:
            return _render_montage(v, bronnen, base_url, shop_name, website, dienst)
        except Exception as ex:
            # proeftijd: lukt het starten van de eigen machine niet, dan maakt Creatomate dit filmpje nog
            # (niet bij een eigen stem: Creatomate kan die niet maken, dan liever opnieuw proberen)
            if (not os.environ.get("CREATOMATE_API_KEY") or getattr(v, "stem", "") == EIGEN
                    or getattr(v, "stijl", "") in EXTRA_STIJLEN):
                raise
            print(f"Video {v.id}: montagemachine niet gestart ({ex}); Creatomate neemt het over")
    lang = v.lang if v.lang in VOICE_IDS else "nl"
    template_id = STIJLEN.get(getattr(v, "stijl", None) or STANDAARD_STIJL, STIJLEN[STANDAARD_STIJL])
    mods = _modificaties(v, bronnen, base_url, shop_name, website, lang, dienst)
    body = {"modifications": mods}
    if getattr(v, "clip", "") and not v.clip.startswith("/"):
        for k in ("product_image.source", "image_2.source", "image_3.source", "image_4.source"):
            mods.pop(k, None)
        body["source"] = _clip_bron(template_id, f"{base_url}/media/{v.clip}", float(v.clip_sec or CLIP_MAX), bronnen)
    elif getattr(v, "echt", False):
        body["source"] = _video_bron(template_id)
    else:
        body["template_id"] = template_id
    r = requests.post("https://api.creatomate.com/v1/renders", timeout=60, headers=_kop(), json=body)
    if r.status_code >= 300:
        raise RuntimeError(f"Creatomate {r.status_code}: {r.text[:200]}")
    data = r.json()
    render = data[0] if isinstance(data, list) else data
    v.render_id = render.get("id", "")


def _start(video_id: int, base_url: str, shop_name: str, website: str):
    echt = False
    with SessionLocal() as db:
        v = db.get(Video, video_id)
        if not v or v.status != "pending":
            return
        from .verbruik import voor as _vv
        _vv(v.company_id, "filmpje")
        try:
            v.status = "processing"
            db.commit()
            lang = v.lang if v.lang in VOICE_IDS else "nl"
            from .models import Media as _M2
            if not [t for t in (v.media_tokens or "").split(",") if t] and not getattr(v, "clip", ""):
                # geen foto's geüpload: het kantoor haalt ze zelf van de website van de klant
                from . import check as _WC
                bron_site = (website or v.site or "").strip()
                gevonden = _WC.fotos_voor_filmpje(bron_site, v.company_id, 4)
                if not gevonden:
                    raise RuntimeError("GEEN_WEBFOTOS")
                nieuwe = []
                for mime, data in gevonden:
                    mw = _M2(company_id=v.company_id, mime=mime, data=data)
                    db.add(mw)
                    db.flush()
                    nieuwe.append(mw.token)
                v.media_tokens = ",".join(nieuwe)
                db.commit()
                print(f"Video {video_id}: {len(nieuwe)} foto's van {bron_site} gehaald")
            _tok = [t for t in v.media_tokens.split(",") if t]
            _med = {m.token: m for m in db.query(_M2).filter(_M2.token.in_(_tok)).all()}
            beelden = [(_med[t].mime, _med[t].data) for t in _tok if t in _med]
            lengte = None
            if getattr(v, "clip", "") and v.clip.startswith("/"):
                # eigen filmpje: klein maken, bewaren als media, upload opruimen
                pad = v.clip
                try:
                    mp4, sec, beeld = clip_verwerken(pad, (getattr(v, "stijl", "") or STANDAARD_STIJL) in VOL_BEELD)
                finally:
                    try:
                        os.remove(pad)
                    except OSError:
                        pass
                mc = _M2(company_id=v.company_id, mime="video/mp4", data=mp4)
                db.add(mc)
                db.flush()
                v.clip, v.clip_sec = mc.token, sec
                db.commit()
                if beeld:
                    beelden = [("image/jpeg", beeld)] + beelden
            if getattr(v, "clip", ""):
                lengte = clip_lengte_doel(float(v.clip_sec or CLIP_MAX), len(_tok))
            if (getattr(v, "eigen_tekst", "") or "").strip():
                v.voiceover, dienst = v.eigen_tekst.strip()[:EIGEN_TEKST_MAX], "merk"   # precies de tekst van de klant
            else:
                v.voiceover, dienst = schrijf_voiceover(v.title, v.description, lang, beelden, bool(v.price),
                                                        lengte=lengte, met_clip=bool(getattr(v, "clip", "")), met_site=bool(website))
            if not v.voiceover:
                raise RuntimeError("Geen voice-overtekst")
            # foto's klaarmaken: rechtop, en bij Foto vol brede foto's bijsnijden rond het onderwerp (logo's heel)
            from .models import Media as _M
            vol = (getattr(v, "stijl", "") or STANDAARD_STIJL) in VOL_BEELD
            alle = [t for t in v.media_tokens.split(",") if t]
            rijen = {m.token: m for m in db.query(_M).filter(_M.token.in_(alle)).all()}
            breed = []
            if vol:
                for t in alle:
                    try:
                        im, _d = _open_rechtop(rijen[t].data)
                        if im.size[0] / im.size[1] > 0.75:
                            breed.append(t)
                    except Exception:
                        pass
            infos = dict(zip(breed, onderwerpen([("image/jpeg", rijen[t].data) for t in breed]))) if breed else {}
            nieuw = []
            for t in alle:
                m = rijen.get(t)
                st = foto_klaarmaken(m.data, vol, infos.get(t)) if m else None
                if st:
                    m2 = _M(company_id=m.company_id, mime="image/jpeg", data=st)
                    db.add(m2)
                    db.flush()
                    nieuw.append(m2.token)
                else:
                    nieuw.append(t)
            if nieuw and ",".join(nieuw) != v.media_tokens:
                v.media_tokens = ",".join(nieuw)
                db.commit()
            fotos = [f"{base_url}/media/{t}" for t in v.media_tokens.split(",") if t]
            echt = bool(getattr(v, "echt", False))
            if echt:
                from . import kling as KL
                if not KL.klaar():
                    raise RuntimeError("FAL_KEY ontbreekt")
                from .models import Media
                tokens = [t for t in v.media_tokens.split(",") if t]
                media = {m.token: m for m in db.query(Media).filter(Media.token.in_(tokens)).all()}
                prompts = beweging_prompts(v.title, v.description, [(media[t].mime, media[t].data) for t in tokens if t in media],
                                           (getattr(v, "beweging", "") or "").strip())
                if len(prompts) != len(fotos):
                    prompts = [KL.PROMPT_ECHT] * len(fotos)
                for f, p in zip(fotos, prompts):
                    print(f"Video {video_id} beweging: {p[:160]}")
                jobs = [KL.start(KL.ECHT_MODEL, f, p) for f, p in zip(fotos, prompts)]
                from .verbruik import noteer as _nt, KLING_PER_SHOT
                _nt("kling", "echte video", company_id=v.company_id, stuks=len(jobs), usd=len(jobs) * KLING_PER_SHOT)
                v.kling = json.dumps({"jobs": jobs, "base_url": base_url, "shop": shop_name, "site": website,
                                      "dienst": dienst, "gestart": time.time()})
                db.commit()
            else:
                _render(v, fotos, base_url, shop_name, website, dienst)
                db.commit()
        except Exception as ex:
            print(f"Video {video_id} mislukt:", ex)
            v.status = "failed"
            v.error = str(ex)[:500]
            db.commit()
            return
    if echt:
        # Zelf blijven kijken tot de bewegende shots klaar zijn, ook als de klant de pagina dichtdoet.
        _ACTIEF.add(video_id)
        try:
            while True:
                time.sleep(10)
                with SessionLocal() as db:
                    v = db.get(Video, video_id)
                    if not v or v.status != "processing" or v.render_id:
                        return
                    kling_verder(db, v)
                    if v.status != "processing" or v.render_id:
                        return
        finally:
            _ACTIEF.discard(video_id)


def kling_verder(db, v):
    """Echte video: vraagt fal.ai hoe het met de shots staat; zijn ze allemaal klaar, dan naar Creatomate."""
    from . import kling as KL
    try:
        info = json.loads(v.kling or "{}")
    except ValueError:
        info = {}
    jobs = info.get("jobs") or []
    if not jobs:
        return
    for job in jobs:
        KL.stand(job)
    v.kling = json.dumps(info)
    if any(j.get("status") == "mislukt" for j in jobs):
        v.status, v.error = "failed", "Bewegend beeld mislukt: " + "; ".join(j.get("fout", "") for j in jobs if j.get("fout"))[:400]
    elif all(j.get("status") == "klaar" for j in jobs):
        try:
            _render(v, [j["url"] for j in jobs], info.get("base_url", ""), info.get("shop", ""), info.get("site", ""),
                    info.get("dienst"))
            print(f"Video {v.id}: bewegend beeld klaar na {int(time.time() - info.get('gestart', time.time()))} sec")
        except Exception as ex:
            v.status, v.error = "failed", str(ex)[:500]
    elif time.time() - info.get("gestart", time.time()) > ECHT_MAX_WACHT:
        v.status, v.error = "failed", "Bewegend beeld duurde te lang"
    db.commit()


def start_op_achtergrond(video_id, base_url, shop_name, website):
    def _taak():
        _BEZIG.add(video_id)
        try:
            _start(video_id, base_url, shop_name, website)
        finally:
            _BEZIG.discard(video_id)
    threading.Thread(target=_taak, daemon=True).start()


def ververs(db, videos):
    """Vraagt bij Creatomate de stand op van filmpjes die nog bezig zijn."""
    if not klaar():
        return
    from datetime import datetime as _dt
    for v in videos:
        # onderbroken (bv. de server herstartte midden in het werk): dan mag de klant het opnieuw proberen
        if (v.status in ("pending", "processing") and not v.render_id and not getattr(v, "kling", "")
                and v.id not in _BEZIG and v.created_at
                and (_dt.utcnow() - v.created_at).total_seconds() > HERSTART_WACHT):
            v.status, v.error = "failed", "Onderbroken, probeer het opnieuw"
            continue
        if v.status == "processing" and getattr(v, "echt", False) and not v.render_id:
            if v.id not in _ACTIEF and v.kling:
                kling_verder(db, v)   # reserve: als de achtergrondtaak door een herstart is gestopt
            continue
        if v.status != "processing" or not v.render_id:
            continue
        if v.render_id.startswith("m:"):
            # eigen montagemachine: de film komt vanzelf terug; alleen opgeven als het veel te lang duurt
            try:
                gestart = int(v.render_id.split("-")[1])
            except (IndexError, ValueError):
                gestart = int(time.time())
            if time.time() - gestart > MONTAGE_MAX_WACHT:
                v.status, v.error = "failed", "De montage duurde te lang"
            continue
        try:
            r = requests.get(f"https://api.creatomate.com/v1/renders/{v.render_id}", timeout=15,
                             headers={"Authorization": f"Bearer {os.environ['CREATOMATE_API_KEY']}"})
            d = r.json()
        except Exception:
            continue
        if d.get("status") == "succeeded" and d.get("url"):
            v.status, v.url, v.thumb = "completed", d["url"], d.get("snapshot_url") or ""
            from .plaatsen import vooraf_maken
            db.commit()
            vooraf_maken(v.id)
            if getattr(v, "clip", "") and not v.clip.startswith("/"):
                # het eigen filmpje zit nu in de film; onze kopie mag weg (opslag blijft klein)
                from .models import Media as _M3
                db.query(_M3).filter(_M3.token == v.clip).delete()
        elif d.get("status") == "failed":
            v.status, v.error = "failed", str(d.get("error_message") or "Render mislukt")[:500]
    db.commit()
