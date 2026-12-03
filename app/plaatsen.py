"""Zelf plaatsen: per kanaal een kant-en-klare tekst bij het filmpje (dec 2026).

De klant plaatst zelf (gratis): tekst kopiëren, filmpje delen naar de app, plakken.
Instagram, TikTok en YouTube krijgen het filmpje; Threads en X werken beter met alleen tekst.
Facebook doet Instagram zelf mee (instelling in Instagram), dus daar maken we niets apart voor.
"""
import json
import re
import threading

_BEZIG = set()          # filmpjes waarvoor nu teksten gemaakt worden (niet dubbel maken)
_SLOT = threading.Lock()

KANALEN = ["instagram", "tiktok", "youtube", "threads", "x"]
MET_FILMPJE = {"instagram", "tiktok", "youtube"}

# Waar de knop "Open ..." heen gaat. Threads en X krijgen de tekst al ingevuld mee.
OPEN = {
    "instagram": "https://www.instagram.com/",
    "tiktok": "https://www.tiktok.com/upload",
    "youtube": "https://studio.youtube.com/",
    "threads": "https://www.threads.net/intent/post?text={tekst}",
    "x": "https://x.com/intent/post?text={tekst}",
}
NAAM = {"instagram": "Instagram", "tiktok": "TikTok", "youtube": "YouTube Shorts", "threads": "Threads", "x": "X"}
TAAL = {"nl": "Nederlands", "en": "Engels", "de": "Duits", "fr": "Frans", "es": "Spaans"}


def _kaal_web(site: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", site or "").rstrip("/")


def maak_teksten(v, winkel: str, site: str) -> dict:
    """Vraagt Claude om één tekst per kanaal, in de taal van het filmpje. Geeft {kanaal: tekst}."""
    from .ai import _client, MODEL
    web = _kaal_web(site)
    prompt = f"""Schrijf plaatsteksten voor een kort reclamefilmpje (staand, 9:16) van een bedrijf.
Taal van alle teksten: {TAAL.get(v.lang, 'Nederlands')}.
Product of dienst: {v.title}
Omschrijving: {v.description or '(geen)'}
Wat de stem in het filmpje zegt: {v.voiceover or '(onbekend)'}
Naam van het bedrijf: {winkel or '(geen)'}
Website: {web or '(geen)'}

Schrijf alsof het bedrijf zelf praat. Noem GEEN prijs en geen bedragen. Verzin niets wat niet in de gegevens staat.
Geen gedachtestreepjes. Elk kanaal krijgt een eigen tekst, niet steeds dezelfde zin.

- instagram: 2 tot 4 korte zinnen, mag 1 of 2 emoji's, eindig met een oproep{' en de website (als gewone tekst)' if web else ''}; daaronder 5 tot 8 passende hashtags.
- tiktok: 1 of 2 korte, pakkende zinnen; daaronder 3 tot 5 hashtags.
- youtube: eerste regel een titel van hoogstens 80 tekens met #shorts erin; daarna een witregel en 2 of 3 zinnen beschrijving{' met de website' if web else ''}.
- threads: alleen tekst zonder filmpje: een persoonlijk, uitnodigend berichtje van 2 tot 4 zinnen dat nieuwsgierig maakt{', met de website' if web else ''}; hoogstens 2 hashtags.
- x: alleen tekst zonder filmpje, hoogstens 240 tekens inclusief alles{', met de website' if web else ''}; hoogstens 2 hashtags.

Geef ALLEEN geldige JSON terug, zonder uitleg, precies zo: {{"instagram": "...", "tiktok": "...", "youtube": "...", "threads": "...", "x": "..."}}"""
    client = _client()
    for _ in (1, 2):
        msg = client.messages.create(model=MODEL, max_tokens=2000, messages=[{"role": "user", "content": prompt}])
        tekst = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        m = re.search(r"\{.*\}", tekst, re.S)
        if not m:
            continue
        try:
            d = json.loads(m.group(0))
        except ValueError:
            continue
        uit = {k: str(d.get(k) or "").strip() for k in KANALEN}
        if all(uit.values()):
            if len(uit["x"]) > 280:
                uit["x"] = uit["x"][:277].rsplit(" ", 1)[0] + "…"
            return uit
    raise RuntimeError("Geen plaatsteksten gekregen")


def _bewaard(v) -> dict | None:
    try:
        d = json.loads(v.teksten or "{}")
        if all(d.get(k) for k in KANALEN):
            return d
    except ValueError:
        pass
    return None


def teksten_van(v, winkel: str, site: str, db) -> dict:
    """De bewaarde teksten, of nieuwe maken (één keer per filmpje) en bewaren.
    Wordt er al aan gewerkt (vooraf, of de klant tikte twee keer), dan even wachten op dat werk."""
    import time
    d = _bewaard(v)
    if d:
        return d
    for _ in range(60):                       # hoogstens een minuut wachten op het werk dat al loopt
        with _SLOT:
            if v.id not in _BEZIG:
                _BEZIG.add(v.id)
                break
        time.sleep(1)
        db.refresh(v)
        d = _bewaard(v)
        if d:
            return d
    try:
        db.refresh(v)
        d = _bewaard(v) or maak_teksten(v, winkel, site)
        v.teksten = json.dumps(d, ensure_ascii=False)
        db.commit()
        return d
    finally:
        _BEZIG.discard(v.id)


def vooraf_maken(video_id: int):
    """Zodra het filmpje klaar is de teksten alvast maken, dan opent Plaatsen meteen."""
    def werk():
        from .models import SessionLocal, Video, Company
        from .verbruik import voor
        try:
            with SessionLocal() as db:
                v = db.get(Video, video_id)
                if not v or v.status != "completed" or _bewaard(v):
                    return
                c = db.get(Company, v.company_id)
                voor(v.company_id, "plaatsteksten")
                teksten_van(v, v.winkel or (c.name if c else ""), v.site or (c.website if c else "") or "", db)
        except Exception as ex:
            print(f"Video {video_id}: plaatsteksten vooraf mislukt:", ex)
    threading.Thread(target=werk, daemon=True).start()
