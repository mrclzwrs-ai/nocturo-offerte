"""Verbruiksmeter: schrijft bij elke handeling op wat Claude, de stem en de montage kostten.

Zo weten we per klant wat het kantoor écht kost (gevraagd door Marcel, 2 dec 2026),
in plaats van te schatten. Fouten in het meten mogen het kantoor nooit stoppen.
"""
import contextvars
import inspect
from datetime import datetime, timedelta

from sqlalchemy import Column, DateTime, Float, Integer, String

# Prijzen in US$, nagekeken op platform.claude.com/docs (2 dec 2026)
CLAUDE_PRIJS = {  # per miljoen tokens: (erin, eruit)
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
ZOEKEN_PER_STUK = 10.0 / 1000          # web search: $10 per 1.000 zoekopdrachten
STEM_PER_TEKEN = 6.0 / 30000           # ElevenLabs Starter: $6 voor 30.000 credits (1 per teken)
MONTAGE_PER_FILM = 0.01                # eigen montagemachine op Render, ± 1 cent (schatting)
KLING_PER_SHOT = 0.25                  # Kling 2.1 Standard via fal.ai

_ctx = contextvars.ContextVar("nocturo_verbruik", default=None)


def voor(company_id, soort: str = ""):
    """Vertel de meter voor welke klant (en welke handeling) het werk nu gebeurt."""
    _ctx.set({"company_id": company_id, "soort": soort})


def _tabel():
    from .models import Base

    class Verbruik(Base):
        __tablename__ = "nocturo_verbruik"
        id = Column(Integer, primary_key=True)
        company_id = Column(Integer, index=True)
        soort = Column(String(60), default="")      # bv. tekst, analyse, stem, montage, kling
        bron = Column(String(30), default="")       # claude / elevenlabs / montage / kling
        tokens_in = Column(Integer, default=0)
        tokens_uit = Column(Integer, default=0)
        zoekopdrachten = Column(Integer, default=0)
        tekens = Column(Integer, default=0)
        stuks = Column(Integer, default=0)
        usd = Column(Float, default=0.0)
        created_at = Column(DateTime, default=datetime.utcnow, index=True)

    return Verbruik


Verbruik = _tabel()


def noteer(bron: str, soort: str = "", company_id=None, usd: float = 0.0, **velden):
    try:
        from .models import SessionLocal
        info = _ctx.get() or {}
        with SessionLocal() as db:
            db.add(Verbruik(company_id=company_id if company_id is not None else info.get("company_id"),
                            soort=(soort or info.get("soort") or "")[:60], bron=bron, usd=round(usd, 6), **velden))
            db.commit()
    except Exception as ex:  # meten mag nooit iets kapot maken
        print("[verbruik] niet genoteerd:", str(ex)[:200], flush=True)


def _waarvoor() -> str:
    """Naam van de functie in het kantoor die Claude aanriep (bv. schrijf_voiceover)."""
    for f in inspect.stack()[2:12]:
        if f.function not in ("create", "_call_tool", "onderzoek", "_meet", "<module>") and "/app/" in f.filename:
            return f.function
    return ""


def _meet(msg, model: str):
    try:
        u = getattr(msg, "usage", None)
        if not u:
            return
        tin = (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) \
            + (getattr(u, "cache_creation_input_tokens", 0) or 0)
        tuit = getattr(u, "output_tokens", 0) or 0
        stu = getattr(u, "server_tool_use", None)
        zoek = (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
        p_in, p_uit = CLAUDE_PRIJS.get(model, CLAUDE_PRIJS["claude-sonnet-5-5"])
        usd = tin / 1e6 * p_in + tuit / 1e6 * p_uit + zoek * ZOEKEN_PER_STUK
        info = _ctx.get() or {}
        noteer("claude", info.get("soort") or _waarvoor(), usd=usd, tokens_in=tin, tokens_uit=tuit, zoekopdrachten=zoek)
    except Exception as ex:
        print("[verbruik] meten mislukt:", str(ex)[:200], flush=True)


class _Berichten:
    def __init__(self, echt):
        self._echt = echt

    def create(self, *a, **kw):
        msg = self._echt.create(*a, **kw)
        _meet(msg, kw.get("model", ""))
        return msg

    def __getattr__(self, naam):
        return getattr(self._echt, naam)


class GemetenClient:
    """Zelfde als de Anthropic-client, maar elke aanroep wordt opgeschreven."""

    def __init__(self, echt):
        self._echt = echt
        self.messages = _Berichten(echt.messages)

    def with_options(self, *a, **kw):
        return GemetenClient(self._echt.with_options(*a, **kw))

    def __getattr__(self, naam):
        return getattr(self._echt, naam)


def overzicht(db, dagen: int = 30):
    """Per klant: kosten per bron over de laatste dagen."""
    from sqlalchemy import func
    sinds = datetime.utcnow() - timedelta(days=dagen)
    rijen = (db.query(Verbruik.company_id, Verbruik.bron, func.count(Verbruik.id), func.sum(Verbruik.usd),
                      func.sum(Verbruik.tekens), func.sum(Verbruik.tokens_in), func.sum(Verbruik.tokens_uit))
             .filter(Verbruik.created_at >= sinds)
             .group_by(Verbruik.company_id, Verbruik.bron).all())
    per = {}
    for cid, bron, n, usd, tekens, tin, tuit in rijen:
        k = per.setdefault(cid, {"totaal": 0.0, "bronnen": {}})
        k["bronnen"][bron] = {"aantal": n, "usd": usd or 0.0, "tekens": tekens or 0, "tokens": (tin or 0) + (tuit or 0)}
        k["totaal"] += usd or 0.0
    return per
