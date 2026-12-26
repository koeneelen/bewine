"""Hard rules that veto a Vivino match. Each comes from a real wrong match found in Dec 2026."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

VIVINO_TYPES = {1: "red", 2: "white", 3: "sparkling", 4: "rose", 7: "sweet", 24: "fortified"}
_ROSE = re.compile(r"\b(ros[eé]|rosado|rosato)\b", re.I)
_AF = re.compile(r"(?<![\d.,])0[,.]?0?\s*%|alcohol.?free|alcoholvrij|sans alcool|alkoholfrei|non.?alcoholic|\bzero\b", re.I)
# Terms are in folded form (see _fold): lower case ASCII, hyphens as spaces.
_STYLES = ["brut nature", "extra brut", "extra dry", "demi sec", "semi seco", "brut", "dolce", "doux"]
_TIERS = ["gran reserva", "reserva", "riserva", "grand cru", "premier cru", "vieilles vignes", "reserve"]

# Words that say where/what a wine is but not who made it. Title left empty after removing them = appellation-only.
_GENERIC = set("""
aoc aop doc docg igp igt dop vdp vin vino wijn wine wein rouge blanc rood wit rosso bianco tinto blanco red white
rose rosado rosato brut sec demi doux dry extra nature cuvee reserve reserva riserva gran grand cru premier superiore
classico classique tradition traditionnelle methode mousseux mousserend sparkling schuimwijn de du des la le les l
d di del della et en sur and fles bouteille bottle bio organic biologisch cl ml l x box bag in
cava champagne cremant prosecco franciacorta asti lambrusco
bordeaux bourgogne burgundy chablis beaujolais macon pouilly fume fuisse sancerre muscadet vouvray chinon touraine
cotes cote coteaux rhone ventoux luberon provence languedoc roussillon corbieres minervois fitou pays oc gascogne
medoc haut graves pessac leognan pomerol emilion saint st margaux pauillac julien estephe listrac moulis entre deux
mers sauternes chateauneuf pape gigondas vacqueyras crozes hermitage alsace loire anjou saumur bergerac cahors
madiran jurancon fronton buzet duras rioja ribera duero rueda navarra priorat penedes toro jumilla valdepenas
la mancha campo borja calatayud carinena somontano bierzo rias baixas cava chianti montalcino brunello montepulciano
nobile valpolicella ripasso amarone soave bardolino barolo barbaresco langhe piemonte barbera dolcetto asti
nebbiolo toscana puglia primitivo manduria salento sicilia terre siciliane abruzzo veneto delle venezie
douro dao vinho verde alentejo porto port mosel rheinhessen pfalz
merlot cabernet sauvignon franc pinot noir grigio gris blanc chardonnay syrah shiraz grenache garnacha tempranillo
malbec carmenere zinfandel sangiovese nero davola negroamaro montepulciano viognier riesling gewurztraminer
chenin semillon muscat moscato verdejo albarino macabeo viura monastrell mourvedre cinsault carignan gamay
crianza superieur villages sevre maine lie petit spumante frizzante dosage zero millesime vintage selection
belgie belgique belgium hongarije hungary oostenrijk austria griekenland greece
france italie italia italy espana spain spanje frankrijk italie portugal chile chili argentina argentinie
australia australie usa california zuid afrika south africa duitsland germany
""".split())


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9%]+", " ", s)


def _cand_text(c: dict[str, Any]) -> str:
    return f"{c.get('winery') or ''} {c.get('name') or ''}"


def _first(terms: list[str], text: str) -> str | None:
    t = f" {_fold(text)} "
    return next((x for x in terms if f" {x} " in t), None)


def _tiers(text: str) -> set[str]:
    t = f" {_fold(text)} ".replace(" 1er cru ", " premier cru ")
    found = set()
    for x in _TIERS:  # longest first, so "gran reserva" is not also counted as "reserva"
        if f" {x} " in t:
            found.add(x)
            t = t.replace(f" {x} ", " ")
    return found


def _colour(listing: dict[str, Any]) -> str | None:
    wt = listing.get("wine_type")
    if _ROSE.search(listing.get("title") or ""):
        return "rose"
    return wt if wt in ("red", "white", "rose") else None


def rule_violation(listing: dict[str, Any], candidate: dict[str, Any]) -> str | None:
    title, ctext = listing.get("title") or "", _cand_text(candidate)
    if bool(listing.get("is_alcohol_free") or _AF.search(title)) != bool(_AF.search(ctext)):
        return "alcohol-free mismatch"
    ctype = VIVINO_TYPES.get(candidate.get("type_id"))
    lcol = _colour(listing)
    c_rose = ctype == "rose" or bool(_ROSE.search(ctext))
    if (lcol == "rose") != c_rose and (lcol is not None or c_rose):
        return f"colour mismatch: listing {lcol or 'not rosé'}, Vivino {'rosé' if c_rose else ctype}"
    if lcol in ("red", "white") and ctype in ("red", "white") and lcol != ctype:
        return f"colour mismatch: listing {lcol}, Vivino {ctype}"
    ls, cs = _first(_STYLES, title), _first(_STYLES, ctext)
    if ls and cs and ls != cs:
        return f"sparkling style mismatch: {ls} vs {cs}"
    lt, ct = _tiers(title), _tiers(ctext)
    if lt != ct:
        return f"tier mismatch: {sorted(lt) or 'none'} vs {sorted(ct) or 'none'}"
    return None


def is_appellation_only(title: str, brand: str | None) -> bool:
    """True when nothing in the title (or brand) names a producer: 'Chablis AOC 75cl'."""
    words = [w for w in _fold(f"{brand or ''} {title}").split() if not re.fullmatch(r"\d+(cl|ml|l)?|\d*%", w)]
    return all(w in _GENERIC for w in words)
