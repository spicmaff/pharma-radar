"""Parse a bounded single-patient procurement question; preserve nonstandard regimens."""
import re

SMALL_COUNTS = {
    "один": 1, "два": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6,
    "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11,
    "двенадцать": 12,
}


def standard_course_question(question, product_names):
    """Recognize a planned single course only if every part has a defined meaning."""
    names = sorted({n.strip() for n in product_names if isinstance(n, str) and n.strip()}, key=len, reverse=True)
    if not names:
        return None
    product = r"(?:" + "|".join(map(re.escape, names)) + r")"
    weight = r"(?P<weight>[0-9]{1,4}(?:[.,][0-9]{1,4})?)\s*(?:кг|kg)"
    count = r"(?P<count>[0-9]{1,3}|" + "|".join(SMALL_COUNTS) + r")"
    patient = r"(?:пациенту|для\s+(?:одного\s+)?пациента)\s+(?:весом|массой)\s+" + weight
    cycles = r"(?:на|за)\s+" + count + r"\s+(?:полных\s+)?(?:цикл|цикла|циклов)(?:\s+лечения)?"
    start = r"(?:сколько\s+(?:флаконов|упаковок)|какое\s+количество\s+флаконов)\s+"
    verb = r"(?:\s+(?:потребуется|понадобится|нужно))?"
    weight_context = r"при\s+(?:массе|весе)(?:\s+пациента)?\s+" + weight
    prefix = r"\s*" + start + product + verb + r"\s+"
    result = None
    for tail in (patient + r"\s+" + cycles, weight_context + r"\s+" + cycles,
                 cycles + r"\s+" + weight_context):
        result = re.fullmatch(prefix + tail + r"\s*[?.!]?\s*", question, re.I)
        if result:
            break
    if not result:
        return None
    value = result["count"].casefold()
    number = int(value) if value.isdecimal() else SMALL_COUNTS[value]
    kg = result["weight"].replace(",", ".")
    if not 1 <= number <= 100 or not 0 < float(kg) <= 1000:
        return None
    return kg, number
