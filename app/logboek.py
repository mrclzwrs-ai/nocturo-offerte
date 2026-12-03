"""Beheer-logboek: schrijft belangrijke gebeurtenissen en een dagelijks overzicht van alle
accounts in het Render-logboek, zodat Claude (alleen lezen) kan zien wat Marcel op /beheer ziet.
Alle regels beginnen met [BEHEER]. Geen wachtwoorden of betaalgegevens."""
import threading
import time
from datetime import datetime


def log(tekst: str):
    try:
        print(f"[BEHEER] {tekst}", flush=True)
    except Exception:
        pass


def _d(x):
    return x.strftime("%Y-%m-%d") if x else "-"


def overzicht():
    from .models import AppSub, Company, Quote, SessionLocal
    try:
        with SessionLocal() as db:
            comps = db.query(Company).filter(Company.is_demo == False).order_by(Company.created_at).all()  # noqa: E712
            subs = {}
            for s in db.query(AppSub).all():
                subs.setdefault(s.company_id, []).append(f"{s.app}={s.status}")
            log(f"OVERZICHT {datetime.utcnow():%Y-%m-%d %H:%M} UTC - {len(comps)} accounts")
            for c in comps:
                n = db.query(Quote).filter(Quote.company_id == c.id).count()
                log(f"ACCOUNT #{c.id} | {c.name} | {c.email} | land={c.country or '-'} | doelgroep={c.doelgroep or '-'} "
                    f"| aangemaakt={_d(c.created_at)} | proef_tot={_d(c.trial_ends)} | betaald_tot={_d(c.paid_until)} "
                    f"| actief={'ja' if c.is_active else 'nee'} | offertes={n} | apps={', '.join(subs.get(c.id, [])) or '-'}")
            log("EINDE OVERZICHT")
    except Exception as ex:
        log(f"overzicht mislukt: {ex}")


def start_dagelijks():
    def loop():
        time.sleep(30)           # eerst de app laten opstarten
        while True:
            overzicht()
            time.sleep(24 * 3600)
    threading.Thread(target=loop, daemon=True, name="beheer-logboek").start()
