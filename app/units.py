"""Разбор количеств и единиц из планера/чеков. Чистые функции без БД."""
import re

_NUM = r"\d+(?:[.,]\d+)?"
_RANGE_RE = re.compile(rf"^~?\s*({_NUM})\s*(?:[–—-]\s*({_NUM}))?$")
_FRACTION_RE = re.compile(r"^(\d+)\s*/\s*(\d+)$")
_PACK_RE = re.compile(rf"^(.+?)\s+по\s+~?\s*({_NUM})\s*(\S+)$")

# каноническая единица и множитель
_BASE_UNITS = {
    "г": ("г", 1.0), "гр": ("г", 1.0), "g": ("г", 1.0),
    "кг": ("г", 1000.0), "kg": ("г", 1000.0),
    "мл": ("мл", 1.0), "ml": ("мл", 1.0),
    "л": ("мл", 1000.0), "l": ("мл", 1000.0),
    "шт": ("шт", 1.0), "штук": ("шт", 1.0), "штуки": ("шт", 1.0), "штука": ("шт", 1.0),
    "pcs": ("шт", 1.0), "stk": ("шт", 1.0),
}

# приведение разговорных единиц к одной форме
_SYNONYMS = {
    "зубчика": "зубчик", "зубчиков": "зубчик",
    "ст.л.": "ст. л.", "ст. ложки": "ст. л.", "ст.ложки": "ст. л.", "столовая ложка": "ст. л.",
    "ч.л.": "ч. л.", "ч. ложки": "ч. л.", "чайная ложка": "ч. л.",
    "стакана": "стакан", "стаканов": "стакан",
    "пакета": "пакет", "пакетов": "пакет", "пакетика": "пакетик", "пакетиков": "пакетик",
    "пачки": "пачка", "пачек": "пачка",
    "банки": "банка", "банок": "банка",
    "бутылки": "бутылка", "бутылок": "бутылка",
    "кубика": "кубик", "кубиков": "кубик",
    "горсти": "горсть", "горстей": "горсть",
}

MEASURED = ("г", "мл", "шт")


def parse_qty(value) -> float | None:
    """Число из количества планера: 2 → 2, "150–200" → 175, "1,5" → 1.5, "1/2" → 0.5, "пара горстей" → None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().lower()
    if not s:
        return None
    m = _RANGE_RE.match(s)
    if m:
        lo = float(m.group(1).replace(",", "."))
        hi = float(m.group(2).replace(",", ".")) if m.group(2) else None
        return (lo + hi) / 2 if hi is not None else lo
    m = _FRACTION_RE.match(s)
    if m and int(m.group(2)):
        return int(m.group(1)) / int(m.group(2))
    return None


def canon_unit(unit) -> tuple[str, float]:
    """Каноническая единица и множитель к ней.

    "кг" → ("г", 1000); "пакетиков по 5 г" → ("г", 5); "зубчика" → ("зубчик", 1); "" → ("", 1).
    """
    u = re.sub(r"\s+", " ", str(unit or "").strip().lower())
    if not u:
        return "", 1.0
    if u in _BASE_UNITS:
        return _BASE_UNITS[u]
    m = _PACK_RE.match(u)
    if m:
        inner = m.group(3).rstrip(".")
        if inner in _BASE_UNITS:
            base, f = _BASE_UNITS[inner]
            return base, float(m.group(2).replace(",", ".")) * f
    u2 = u.rstrip(".") if u.rstrip(".") in _BASE_UNITS else u
    if u2 in _BASE_UNITS:
        return _BASE_UNITS[u2]
    return _SYNONYMS.get(u, u), 1.0


def convert(qty: float | None, unit) -> tuple[float | None, str]:
    """Количество в канонической единице."""
    cu, f = canon_unit(unit)
    return (None if qty is None else qty * f), cu


def norm_name(name: str) -> str:
    """Нормализованное имя для поиска/дедупликации."""
    s = str(name or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"'“”„()\[\],.:;!?]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def fmt_qty(q: float | None):
    if q is None:
        return None
    r = round(q, 2)
    return int(r) if r == int(r) else r
