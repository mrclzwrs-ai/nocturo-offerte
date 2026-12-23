import os
import secrets
from datetime import datetime, timedelta

from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./nocturo_offerte.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
if DATABASE_URL.startswith("postgresql://"):
    # SQLAlchemy 2.1 kiest anders psycopg 3; wij gebruiken psycopg2
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    pool_pre_ping=True,
)
# Eigen vakje (schema) binnen een gedeelde Postgres-database, zodat Offerte
# niet in de weg zit van andere apps die dezelfde database gebruiken.
DB_SCHEMA = os.environ.get("DB_SCHEMA", "").strip()
if DB_SCHEMA and not DATABASE_URL.startswith("sqlite"):
    from sqlalchemy import event, text

    @event.listens_for(engine, "connect")
    def _set_search_path(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute(f'CREATE SCHEMA IF NOT EXISTS "{DB_SCHEMA}"')
        cur.execute(f'SET search_path TO "{DB_SCHEMA}"')
        cur.close()
        dbapi_conn.commit()

SessionLocal = sessionmaker(bind=engine, autoflush=False)
Base = declarative_base()

TRIAL_DAYS = 7


class Company(Base):
    __tablename__ = "companies"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    name = Column(String(255), nullable=False)
    address = Column(String(255), default="")
    postcode_city = Column(String(255), default="")
    country = Column(String(100), default="")
    phone = Column(String(100), default="")
    website = Column(String(255), default="")
    coc = Column(String(100), default="")
    vat_no = Column(String(100), default="")
    iban = Column(String(100), default="")
    logo_data = Column(Text, default="")  # data:image/...;base64,...
    accent = Column(String(20), default="#0F8B78")
    lang = Column(String(5), default="nl")
    default_vat = Column(Float, default=21.0)
    validity_days = Column(Integer, default=30)
    prefix = Column(String(20), default="OFF-")
    next_number = Column(Integer, default=1)
    terms = Column(Text, default="")
    doelgroep = Column(String(10), default="")   # b2b / b2c, gekozen bij de eerste keer inloggen
    is_demo = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)   # Marcel kan een account aan/uit zetten
    paid_until = Column(DateTime, nullable=True)  # gezet zodra er betaald wordt
    trial_ends = Column(DateTime, default=lambda: datetime.utcnow() + timedelta(days=TRIAL_DAYS))
    created_at = Column(DateTime, default=datetime.utcnow)

    products = relationship("Product", back_populates="company", cascade="all, delete-orphan")
    quotes = relationship("Quote", back_populates="company", cascade="all, delete-orphan")

    def access_ok(self) -> bool:
        if not self.is_active:
            return False
        if self.is_demo or getattr(self, "_extra_toegang", False):
            return True
        now = datetime.utcnow()
        if self.paid_until and self.paid_until > now:
            return True
        return bool(self.trial_ends and self.trial_ends > now)

    def trial_days_left(self):
        if getattr(self, "_extra_toegang", False):
            return None
        if self.is_demo or (self.paid_until and self.paid_until > datetime.utcnow()):
            return None
        if not self.trial_ends:
            return 0
        return max(0, (self.trial_ends - datetime.utcnow()).days + 1)


class Product(Base):
    __tablename__ = "products"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    unit = Column(String(50), default="")
    price = Column(Float, default=0.0)  # excl. btw
    vat = Column(Float, default=21.0)
    company = relationship("Company", back_populates="products")


class Quote(Base):
    __tablename__ = "quotes"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    number = Column(String(50), nullable=False)
    status = Column(String(20), default="concept")  # concept / verstuurd / akkoord / afgewezen
    lang = Column(String(5), default="nl")
    customer_name = Column(String(255), default="")
    customer_company = Column(String(255), default="")
    customer_email = Column(String(255), default="")
    customer_address = Column(Text, default="")
    title = Column(String(255), default="")
    intro = Column(Text, default="")
    closing = Column(Text, default="")
    lines_json = Column(Text, default="[]")
    notes_json = Column(Text, default="[]")  # punten om na te kijken (van de AI)
    request_text = Column(Text, default="")
    date = Column(DateTime, default=datetime.utcnow)
    valid_until = Column(DateTime, nullable=True)
    token = Column(String(64), unique=True, index=True, default=lambda: secrets.token_urlsafe(24))
    sent_at = Column(DateTime, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decided_by = Column(String(255), default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    company = relationship("Company", back_populates="quotes")


class AppSub(Base):
    """Welke Nocturo-apps een account huurt (behalve Offerte, die heeft eigen proef/betaald)."""
    __tablename__ = "nocturo_apps"
    __table_args__ = (UniqueConstraint("company_id", "app", name="uq_company_app"),)
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    app = Column(String(30), nullable=False)          # search / video / pling / controlroom
    status = Column(String(20), default="aangevraagd")  # aangevraagd / actief / uit
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)


class StripeSub(Base):
    """Koppelt een Stripe-abonnement aan een klant en een maat/app, zodat opzeggen vanzelf gaat."""
    __tablename__ = "nocturo_stripe_sub"
    stripe_id = Column(String(80), primary_key=True)       # sub_... van Stripe
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    app = Column(String(30), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class StripeEvent(Base):
    """Stripe stuurt een seintje soms twee keer; zo verwerken we elk seintje maar één keer."""
    __tablename__ = "nocturo_stripe_event"
    event_id = Column(String(80), primary_key=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class VideoExtra(Base):
    """Bijgekochte filmpjes (pakket van 10), gelden voor de maand waarin ze gekocht zijn."""
    __tablename__ = "nocturo_video_extra"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    maand = Column(String(7), nullable=False)   # JJJJ-MM
    aantal = Column(Integer, default=10)
    created_at = Column(DateTime, default=datetime.utcnow)


class SAProfiel(Base):
    """Search & Analyze-instellingen van één klant."""
    __tablename__ = "nocturo_sa_profiel"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, unique=True, index=True)
    aanbod = Column(Text, default="")          # wat je verkoopt en waarom het past bij webwinkels
    link = Column(String(255), default="")      # jouw website
    afzender = Column(String(255), default="")  # naam onder de mail
    smtp_user = Column(String(255), default="")
    smtp_pass = Column(Text, default="")        # versleuteld
    smtp_server = Column(String(255), default="smtp.gmail.com")
    smtp_port = Column(Integer, default=465)
    landen = Column(String(100), default="NL,BE")
    niche = Column(String(255), default="")
    per_dag = Column(Integer, default=10)
    aan = Column(Boolean, default=False)        # dagelijkse ronde aan/uit
    laatste_ronde = Column(DateTime, nullable=True)
    melding = Column(Text, default="")          # laatste fout of opmerking


class SALead(Base):
    """Eén winkel die Search & Analyze voor een klant heeft gevonden en gemaild."""
    __tablename__ = "nocturo_sa_lead"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    domein = Column(String(255), default="", index=True)
    email = Column(String(255), default="")
    winkelnaam = Column(String(255), default="")
    website = Column(String(255), default="")
    land = Column(String(10), default="")
    onderwerp = Column(String(255), default="")
    tekst = Column(Text, default="")
    rapport = Column(Text, default="")
    status = Column(String(30), default="verstuurd")  # verstuurd / mislukt
    fout = Column(Text, default="")
    variant = Column(String(5), default="")     # A = oude korte brief, B = nieuwe brief zonder link
    taal = Column(String(5), default="")
    bericht_id = Column(String(255), default="")
    herinnerd_op = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Media(Base):
    """Foto's die klanten uploaden (voor Video Ads); openbaar op /media/<token>."""
    __tablename__ = "nocturo_media"
    id = Column(Integer, primary_key=True)
    token = Column(String(64), unique=True, index=True, default=lambda: secrets.token_urlsafe(24))
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    mime = Column(String(50), default="image/jpeg")
    data = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class EigenStem(Base):
    """Eigen stem (13 dec 2026): één opname per bedrijf, met toestemming van de spreker.
    De montagemachine maakt er een ElevenLabs-kloon van; die blijft staan zolang hij gebruikt wordt
    en gaat weg na 14 dagen zonder gebruik, of meteen als de opname vervangen/verwijderd wordt."""
    __tablename__ = "nocturo_eigen_stem"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, unique=True, index=True)
    mime = Column(String(50), default="audio/mpeg")
    data = Column(LargeBinary, nullable=False)
    toestemming = Column(Text, default="")        # de precieze tekst waar de klant ja op zei
    created_at = Column(DateTime, default=datetime.utcnow)
    # (14 dec 2026) de kloon bij ElevenLabs blijft staan zolang hij gebruikt wordt; na 14 dagen weg
    kloon_naam = Column(String(120), default=None)
    kloon_gebruikt = Column(DateTime, default=None)


class Klant(Base):
    """Voor wie werk je? Een klant van de gebruiker (bijv. Ronald werkt voor een andere zaak)."""
    __tablename__ = "nocturo_klant"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    naam = Column(String(255), default="")
    website = Column(String(255), default="")
    doel = Column(String(40), default="")
    wens = Column(Text, default="")
    lang = Column(String(5), default="nl")
    doeltaal = Column(String(5), default="")          # taal van de berichten voor de doelgroep ('' = automatisch)
    kanalen = Column(Text, default="")                # links naar eigen kanalen die de gebruiker zelf opgeeft
    diepte = Column(String(10), default="grondig")    # snel / grondig
    status = Column(String(20), default="pending")   # pending / processing / klaar / failed
    plan = Column(Text, default="")                   # json met onderzoek en voorstel
    error = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class ZaalClip(Base):
    """Korte filmpjes van de robots in de vergaderkamer (wachtscherm). Eén keer gemaakt met Kling."""
    __tablename__ = "nocturo_zaalclip"
    id = Column(Integer, primary_key=True)
    scene = Column(String(30), default="")
    prompt = Column(Text, default="")
    kling = Column(Text, default="")          # json met de opdracht bij fal.ai
    status = Column(String(20), default="bezig")  # bezig / klaar / mislukt
    token = Column(String(64), default="")    # Media-token van het mp4-filmpje
    actief = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Video(Base):
    """Eén Video Ads-filmpje."""
    __tablename__ = "nocturo_video"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    title = Column(String(255), default="")
    price = Column(Float, default=0.0)
    description = Column(Text, default="")
    lang = Column(String(5), default="nl")
    stijl = Column(String(20), default="foto")    # foto / luxe / licht
    muziek = Column(String(60), default="")       # leeg = het kantoor kiest
    stem = Column(String(10), default="")         # leeg = moedertaalstem, man / vrouw
    echt = Column(Boolean, default=False)         # Echte video: foto's gaan bewegen (Kling), kost 3 filmpjes
    kling = Column(Text, default="")              # json met de Kling-opdrachten bij fal.ai
    beweging = Column(Text, default="")           # wat de klant zelf wil zien bewegen (Echte video)
    clip = Column(String(255), default="")        # eigen filmpje: eerst pad van de upload, daarna media-token
    clip_sec = Column(Float, default=0.0)         # lengte van het eigen filmpje in seconden (max 30)
    winkel = Column(String(255), default="")      # naam van de winkel in het filmpje
    site = Column(String(255), default="")        # website in het filmpje
    eigen_tekst = Column(Text, default="")        # eigen tekst voor de stem; leeg = het kantoor schrijft hem
    slot = Column(Text, default="")               # json: slotzin, regels, knop (eindscherm van de extra stijlen)
    plan_id = Column(String(120), default="")     # gemaakt via het filmplan (app/filmplan.py)
    onderaan = Column(String(10), default="")     # onderste regel: "naam", "site" of leeg (het kantoor kiest)
    media_tokens = Column(Text, default="")      # komma-gescheiden
    voiceover = Column(Text, default="")
    teksten = Column(Text, default="")            # json: plaatstekst per kanaal (tiktok, instagram, youtube, threads, x)
    status = Column(String(20), default="pending")  # pending / processing / completed / failed
    render_id = Column(String(100), default="")
    url = Column(String(500), default="")
    thumb = Column(String(500), default="")
    error = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class WebsiteCheck(Base):
    """Eén website-check met verkoopplan (hoort bij Video Ads)."""
    __tablename__ = "nocturo_check"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    url = Column(String(500), default="")
    status = Column(String(20), default="pending")  # pending / processing / done / failed
    result_json = Column(Text, default="")
    error = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class WebsiteCijfer(Base):
    """Gratis websitecijfer voor bezoekers zonder account (de voordeur van het kantoor)."""
    __tablename__ = "nocturo_websitecijfer"
    id = Column(Integer, primary_key=True)
    token = Column(String(40), unique=True, nullable=False)
    url = Column(String(500), default="")
    host = Column(String(255), default="", index=True)
    lang = Column(String(5), default="nl")
    status = Column(String(20), default="bezig")  # bezig / klaar / mislukt
    result_json = Column(Text, default="")
    error = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


SA_KOLOMMEN = (("variant", "VARCHAR(5) DEFAULT ''"), ("taal", "VARCHAR(5) DEFAULT ''"),
               ("bericht_id", "VARCHAR(255) DEFAULT ''"), ("herinnerd_op", "TIMESTAMP"))


def init_db():
    from . import verbruik  # noqa: F401  (tabel nocturo_verbruik)
    Base.metadata.create_all(engine)
    # nieuwe kolommen bij bestaande tabellen
    from sqlalchemy import text as _sql
    try:
        with engine.begin() as con:
            if engine.dialect.name == "postgresql":
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS stijl VARCHAR(20) DEFAULT 'foto'"))
                for kol, soort in SA_KOLOMMEN:
                    con.execute(_sql(f"ALTER TABLE nocturo_sa_lead ADD COLUMN IF NOT EXISTS {kol} {soort}"))
                con.execute(_sql("ALTER TABLE nocturo_eigen_stem ADD COLUMN IF NOT EXISTS kloon_naam VARCHAR(120)"))
                con.execute(_sql("ALTER TABLE nocturo_eigen_stem ADD COLUMN IF NOT EXISTS kloon_gebruikt TIMESTAMP"))
                con.execute(_sql("ALTER TABLE companies ADD COLUMN IF NOT EXISTS doelgroep VARCHAR(10) DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS muziek VARCHAR(60) DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS winkel VARCHAR(255) DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS site VARCHAR(255) DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS stem VARCHAR(10) DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS echt BOOLEAN DEFAULT FALSE"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS kling TEXT DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS beweging TEXT DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS clip VARCHAR(255) DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS clip_sec FLOAT DEFAULT 0"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS onderaan VARCHAR(10) DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS eigen_tekst TEXT DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS slot TEXT DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS plan_id VARCHAR(120) DEFAULT ''"))
                con.execute(_sql("CREATE UNIQUE INDEX IF NOT EXISTS nocturo_video_plan_uniek ON nocturo_video (plan_id) WHERE plan_id <> ''"))
                con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN IF NOT EXISTS teksten TEXT DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_klant ADD COLUMN IF NOT EXISTS doeltaal VARCHAR(5) DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_klant ADD COLUMN IF NOT EXISTS kanalen TEXT DEFAULT ''"))
                con.execute(_sql("ALTER TABLE nocturo_klant ADD COLUMN IF NOT EXISTS diepte VARCHAR(10) DEFAULT 'grondig'"))
            else:
                sk = [r[1] for r in con.execute(_sql("PRAGMA table_info(nocturo_sa_lead)"))]
                for kol, soort in SA_KOLOMMEN:
                    if kol not in sk:
                        con.execute(_sql(f"ALTER TABLE nocturo_sa_lead ADD COLUMN {kol} {soort}"))
                kols = [r[1] for r in con.execute(_sql("PRAGMA table_info(nocturo_video)"))]
                if "stijl" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN stijl VARCHAR(20) DEFAULT 'foto'"))
                if "muziek" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN muziek VARCHAR(60) DEFAULT ''"))
                if "stem" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN stem VARCHAR(10) DEFAULT ''"))
                if "echt" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN echt BOOLEAN DEFAULT 0"))
                if "kling" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN kling TEXT DEFAULT ''"))
                if "beweging" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN beweging TEXT DEFAULT ''"))
                if "clip" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN clip VARCHAR(255) DEFAULT ''"))
                if "clip_sec" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN clip_sec FLOAT DEFAULT 0"))
                if "onderaan" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN onderaan VARCHAR(10) DEFAULT ''"))
                if "teksten" not in kols:
                    con.execute(_sql("ALTER TABLE nocturo_video ADD COLUMN teksten TEXT DEFAULT ''"))
                kk = [r[1] for r in con.execute(_sql("PRAGMA table_info(nocturo_klant)"))]
                if kk and "doeltaal" not in kk:
                    con.execute(_sql("ALTER TABLE nocturo_klant ADD COLUMN doeltaal VARCHAR(5) DEFAULT ''"))
                if kk and "kanalen" not in kk:
                    con.execute(_sql("ALTER TABLE nocturo_klant ADD COLUMN kanalen TEXT DEFAULT ''"))
                if kk and "diepte" not in kk:
                    con.execute(_sql("ALTER TABLE nocturo_klant ADD COLUMN diepte VARCHAR(10) DEFAULT 'grondig'"))
                for kol in ("winkel", "site"):
                    if kol not in kols:
                        con.execute(_sql(f"ALTER TABLE nocturo_video ADD COLUMN {kol} VARCHAR(255) DEFAULT ''"))
                kols = [r[1] for r in con.execute(_sql("PRAGMA table_info(companies)"))]
                if "doelgroep" not in kols:
                    con.execute(_sql("ALTER TABLE companies ADD COLUMN doelgroep VARCHAR(10) DEFAULT ''"))
    except Exception as ex:
        print("Kolom stijl toevoegen mislukt:", ex)
