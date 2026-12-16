"""Onderwerp en brief in de taal van de winkel. De onderwerpen zijn de echte van 11, 15 en 16 december 2026."""
import json, os, tempfile
from types import SimpleNamespace as N
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mkdtemp() + "/t.db")
import pytest
from app.sa import klant as K, taalcheck as T

FOUT = """jullie Cheesy Pizza Cowgirl|jullie Career Galaxy Poster|jullie Jamaican Me Crazy clutch|jullie Cheer Bow hoodie|jullie F8X front lips|jullie roast beef pierogi|jullie Ed Hoch-bundels|jullie nieuwe winkel|jullie Nosecoat keychains|jullie Macbook-toetsringen|jullie skateshop in Tampa|jullie Sleep Gear Pack|jullie Après Ski hoodie|jullie Silky Lounge Set""".split("|")
GOED = """your Woodberry Loft|your Eibon Sleeve|your Beatles tour posters|your Bedeviled With Meetings kit|your ramp retainers|your founder's story|the story behind LinkStyle|your Vashon Island broadforks|your Going Bananas oil|your Husqvarna FS400 saw|Railroad Heritage issue 4|your curly koa scales|your West Texas BBQ Heat|your Pillow Talk Kit|your white pine facial steam|your W1-Pro Impact Suit""".split("|")
BRIEF = {
    "EN": "Hi,\n\nYour skate shop has been part of Tampa for years, and you can feel that on the site.\n\nGood products, but people scroll past photos and making videos takes time. ShopReels turns your products into short videos.\n\nIs video something you want to work on this year? You can try it free for the first 7 days.\n\nMarcel",
    "NL": "Hoi,\n\nJullie skateshop hoort al jaren bij Tampa en dat voel je op de site.\n\nMooie producten, maar mensen scrollen voorbij foto's en zelf filmpjes maken kost tijd. ShopReels maakt van jullie producten korte filmpjes.\n\nIs video iets waar jullie dit jaar mee aan de slag willen? De eerste 7 dagen zijn gratis.\n\nMarcel",
    "DE": "Hallo,\n\neuer Skateshop gehört seit Jahren zu Tampa, und das spürt man auf der Seite.\n\nSchöne Produkte, aber die Leute scrollen an Fotos vorbei, und eigene Videos kosten Zeit. ShopReels macht aus den Produkten kurze Videos.\n\nIst Video ein Thema für euch? Die ersten 7 Tage sind kostenlos.\n\nMarcel",
    "ES": "Hola,\n\nvuestra tienda lleva años en Tampa y eso se nota en la web.\n\nLos productos son bonitos, pero la gente pasa de largo con las fotos y hacer vídeos lleva tiempo. ShopReels convierte los productos en vídeos cortos.\n\n¿Es el vídeo algo en lo que queréis trabajar este año? Los primeros 7 días son gratis.\n\nMarcel"}
OND = {"EN": "your skate shop in Tampa", "NL": "jullie skateshop in Tampa", "DE": "euer Skateshop in Tampa", "ES": "vuestra tienda en Tampa"}

def test_echte_onderwerpen():
    assert len(FOUT) == 14 and len(GOED) == 16
    assert [o for o in FOUT if T.verkeerd(o, BRIEF["EN"], "EN") != "onderwerp"] == []
    assert [o for o in GOED if T.verkeerd(o, BRIEF["EN"], "EN")] == []

@pytest.mark.parametrize("wil", list(BRIEF))
@pytest.mark.parametrize("is_", list(BRIEF))
def test_alle_talen(wil, is_):
    assert T.verkeerd(OND[wil], BRIEF[is_], wil) == ("" if wil == is_ else "mail")
    assert T.verkeerd(OND[is_], BRIEF[wil], wil) == ("" if wil == is_ else "onderwerp")

def schrijf(monkeypatch, antwoorden, taal="EN"):
    monkeypatch.setattr(K.det, "verzamel_winkeltekst", lambda w: ("shop text", ""))
    vragen, rest = [], list(antwoorden)
    def ai(p):
        vragen.append(p); o, m = rest.pop(0)
        return json.dumps({"rapport": "ok", "onderwerp": o, "mail": m})
    p = N(aanbod="a", afzender="Marcel", link="https://shopreelsapp.com", smtp_user="a@b.nl")
    return K.schrijf_mail({"website": "https://x.com", "domein": "x.com", "taal": taal}, p, ai=ai), vragen

def test_fout_wordt_opnieuw_geschreven(monkeypatch):
    uit, vragen = schrijf(monkeypatch, [(OND["NL"], BRIEF["EN"]), (OND["EN"], BRIEF["EN"])])
    assert uit[0] == OND["EN"] and len(vragen) == 2 and "was fout" in vragen[1]

def test_blijft_het_fout_dan_geen_brief(monkeypatch):
    uit, vragen = schrijf(monkeypatch, [(OND["NL"], BRIEF["NL"])] * 3)
    assert uit is None and len(vragen) == 3

def test_nederlandse_winkel_houdt_nederlands(monkeypatch):
    uit, vragen = schrijf(monkeypatch, [(OND["NL"], BRIEF["NL"])], "NL")
    assert uit[0] == OND["NL"] and len(vragen) == 1
