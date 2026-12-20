import pytest

from app.units import canon_unit, convert, norm_name, parse_qty


@pytest.mark.parametrize("raw,expected", [
    (2, 2.0), ("1", 1.0), ("150–200", 175.0), ("1-2", 1.5), ("2–3", 2.5), ("1,5", 1.5), ("1/2", 0.5),
    ("~100", 100.0), ("пара горстей", None), ("", None), (None, None), ("по желанию", None),
])
def test_parse_qty(raw, expected):
    assert parse_qty(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("кг", ("г", 1000.0)), ("г", ("г", 1.0)), ("л", ("мл", 1000.0)), ("шт", ("шт", 1.0)),
    ("пакетиков по 5 г", ("г", 5.0)), ("банки по 137 г", ("г", 137.0)), ("пачки по 800 г", ("г", 800.0)),
    ("зубчика", ("зубчик", 1.0)), ("", ("", 1.0)), ("ст. л.", ("ст. л.", 1.0)),
])
def test_canon_unit(raw, expected):
    assert canon_unit(raw) == expected


def test_convert():
    assert convert(2, "пачки по 800 г") == (1600.0, "г")
    assert convert(None, "г") == (None, "г")


def test_norm_name():
    assert norm_name("Гречка «Житница»") == "гречка житница"
    assert norm_name("Мёд") == "мед"
