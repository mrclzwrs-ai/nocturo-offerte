"""Controle: zijn onderwerp en brief echt in de taal van de winkel? (dec 2026)

Aanleiding: 14 van 30 brieven aan Engelstalige winkels hadden een Nederlands onderwerp ("jullie skateshop in Tampa").
Een brief die hier niet doorheen komt, gaat niet de deur uit."""
import re

# Gewone woordjes die in de brief zelf vaak voorkomen.
GEWOON = {
    "NL": "de het een en van is dat je jullie ik voor met niet op maar zijn aan ook om bij naar wat hoe geen wordt kan",
    "EN": "the a and of is that you your i for with not on but are to also in at what how no it can this be we",
    "DE": "der die das ein eine und von ist dass sie ihr ihre ich für mit nicht auf aber sind zu auch wie kein wird kann",
    "ES": "el la los las un una y de es que tu su vuestra vuestro yo para con no en pero son también cómo por puede se",
}
GEWOON = {k: set(v.split()) for k, v in GEWOON.items()}
# Woorden die in een kort onderwerp de taal meteen verraden (en bijna nooit in een productnaam zitten).
VERRAADT = {
    "NL": "jullie jouw jou uw het een voor met bij naar nieuwe mooie onze waarom hoe verhaal winkel webshop filmpjes filmpje".split(),
    "EN": "your the with about from story behind why how new".split(),
    "DE": "ihr ihre ihren ihrem euer eure eurem der das für mit über und neue neuen warum wie".split(),
    "ES": "vuestra vuestro vuestras vuestros tu tus su sus el los las para con sobre nueva nuevo historia".split(),
}
VERRAADT = {k: set(v) for k, v in VERRAADT.items()}
VERRAADT["NL"] -= {"webshop", "met"}    # ook gewoon in het Engels of Duits


def _woorden(tekst: str) -> list:
    tekst = re.sub(r"https?://\S+", " ", tekst or "")
    return re.findall(r"[a-zà-ÿß]+", tekst.lower())


def verkeerd(onderwerp: str, mail: str, taal: str) -> str:
    """Leeg als het klopt, anders wat er in de verkeerde taal staat."""
    taal = taal if taal in GEWOON else "EN"
    w = set(_woorden(onderwerp))
    if not w & VERRAADT[taal] and any(w & v for k, v in VERRAADT.items() if k != taal):
        return "onderwerp"
    if taal != "NL" and w & {"jullie", "jouw"}:
        return "onderwerp"
    lijst = _woorden(mail)
    telling = {k: sum(x in v for x in lijst) for k, v in GEWOON.items()}
    if telling[taal] < max(telling.values()) or telling[taal] < 3:
        return "mail"
    return ""
