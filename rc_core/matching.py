"""Compare explicit viewport and monetary requirements with the proposed proof."""

import re
from decimal import Decimal

PIXELS = re.compile(r"\b([0-9]{3,4})\s*(?:px|пиксел\w*|пкс?)\b", re.I)
SCREEN = re.compile(
    r"\b(?:screen|viewport|mobile|desktop|at|экран\w*|мобильн\w*|десктоп\w*)\b", re.I
)
MOBILE = re.compile(r"\b(?:mobile|phone|мобильн\w*|телефон\w*)\b", re.I)
FIT = re.compile(
    r"\b(?:fits?|overflow|horizontal scroll\w*|помеща\w*|влеза\w*|вмеща\w*|горизонтальн\w*\s+прокрут\w*|переполнен\w*)\b",
    re.I,
)
PRICE = re.compile(
    r"\b(?:price|cost|total|subtotal|amount|сумм\w*|цен(?:а|у|ы|е|ой)|итог\w*|стоимост\w*)\b",
    re.I,
)
CURRENCIES = {
    "₸": "KZT",
    "ТЕНГЕ": "KZT",
    "ТГ": "KZT",
    "$": "USD",
    "€": "EUR",
    "₽": "RUB",
}
UNIT = r"(?:₸|\$|€|₽|KZT|USD|EUR|RUB|тенге|тг)"
NUMBER = r"[+−-]?(?:[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+|[0-9]+)(?:[.,][0-9]{1,2})?"
MONEY = re.compile(
    rf"(?<![\w.,+−-])(?:({UNIT})\s*({NUMBER})|({NUMBER})\s*({UNIT}))(?!\w|[.,][0-9])",
    re.I,
)
TWICE = re.compile(
    r"\b(?:(?:двух|два|2)\s+(?:добавлен\w*|нажат\w*|клик\w*)|(?:two|2)\s+(?:additions|clicks)|(?:add|click)\s+twice)\b",
    re.I,
)


def amounts(text):
    result = []
    for match in MONEY.finditer(text):
        prefix, a, b, suffix = match.groups()
        currency = (prefix or suffix).upper()
        value = Decimal("".join((a or b).split()).replace(",", ".").replace("−", "-"))
        result.append((value, CURRENCIES.get(currency, currency)))
    return result


def mismatch(text, check):
    """Return an actionable gap without executing the check or inspecting app data."""
    if not check or not check.has_assertion:
        return None
    steps = check.steps
    last_action = max(
        (i for i, s in enumerate(steps) if s.action in ("click", "fill")), default=-1
    )
    assertions = steps[last_action + 1 :]
    fit = FIT.search(text)
    widths = (
        {int(w) for w in PIXELS.findall(text)}
        if fit or SCREEN.search(text) or MOBILE.search(text)
        else set()
    )
    if len(widths) > 1:
        return "Split different viewport widths into separate criteria."
    if widths and (check.local or check.width not in widths):
        return f"Use a browser width of {next(iter(widths))} px for this criterion."
    if fit and (widths or SCREEN.search(text) or MOBILE.search(text)):
        if not widths and MOBILE.search(text) and check.width > 480:
            return "Use a mobile viewport of 320–480 px or specify the exact width."
        if not any(s.action == "fits" for s in assertions):
            return "Assert fits after the final action to check horizontal overflow."
    if not PRICE.search(text):
        return None
    values = amounts(text)
    if not values:
        return None
    if len(values) > 1:
        return "Split multiple monetary amounts into separate criteria."
    if TWICE.search(text) and sum(s.action == "click" for s in steps) != 2:
        return "Perform exactly two clicks, then assert the final amount and currency with text."
    expected = values[0]
    last_text = next((s.value for s in reversed(assertions) if s.action == "text"), "")
    if amounts(last_text) != [expected]:
        return f"Assert the final visible text with {expected[0]} {expected[1]} after the last action."
    return None
