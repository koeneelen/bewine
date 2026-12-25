from bewine.match_rules import is_appellation_only, rule_violation


def L(title, wine_type=None, brand=None):
    return {"title": title, "wine_type": wine_type, "brand": brand}


def C(name, winery="", type_id=None):
    return {"name": name, "winery": winery, "type_id": type_id}


def test_rose_sparkling_vs_white_brut():
    v = rule_violation(L("Cava Brut Rosé 75 cl", "sparkling"), C("Cava Brut", "Pere de Moncada", 3))
    assert v and "colour" in v


def test_alcohol_free_vs_alcoholic():
    v = rule_violation(L("Freixenet 0,0% red wine", "red"), C("Rioja Gran Reserva", "Baron de Ley", 1))
    assert v and "alcohol-free" in v
    v = rule_violation(L("Rioja Gran Reserva", "red"), C("Alcohol-Free Tempranillo", "Torres", 1))
    assert v and "alcohol-free" in v


def test_sparkling_style():
    v = rule_violation(L("Cava brut 75 cl", "sparkling"), C("Cava Brut Nature Reserva", "Pere de Moncada", 3))
    assert v and "sparkling style" in v


def test_red_vs_white():
    v = rule_violation(L("Chablis 75 cl", "white"), C("Bourgogne Pinot Noir", "Louis Jadot", 1))
    assert v and "colour" in v


def test_appellation_only():
    assert is_appellation_only("Chablis AOC 75cl", None) is True
    assert is_appellation_only("Mathilde Lafleur Chablis 75cl", None) is False
    assert is_appellation_only("Pouilly Fumé 75 cl", "") is True
    assert is_appellation_only("Côtes du Rhône rouge 75 cl", None) is True
    assert is_appellation_only("Chablis 75 cl", "Mathilde Lafleur") is False


def test_tier():
    v = rule_violation(L("Campo Viejo Rioja reserva", "red"), C("Gran Reserva", "Campo Viejo", 1))
    assert v and "tier" in v
    assert rule_violation(L("Campo Viejo Rioja reserva", "red"), C("Reserva", "Campo Viejo", 1)) is None


def test_plain_match_passes():
    assert rule_violation(L("Cava Brut Rosé", "sparkling"), C("Cava Brut Rosé", "Freixenet", 3)) is None
