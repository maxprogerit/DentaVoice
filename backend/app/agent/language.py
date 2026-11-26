"""Cheap language detection for labeling calls (dashboard filter). Not used for routing."""

import re

_ES_MARKERS = re.compile(
    r"[ñ¿¡áéíóú]|\b(hola|gracias|cita|quiero|usted|por favor|buenos|buenas|necesito|mañana|dolor|muela)\b",
    re.IGNORECASE,
)


def detect(texts: list[str], default: str) -> str:
    joined = " ".join(texts)
    if not joined.strip():
        return default
    cyrillic = sum(1 for ch in joined if "Ѐ" <= ch <= "ӿ")
    letters = sum(1 for ch in joined if ch.isalpha()) or 1
    if cyrillic / letters > 0.3:
        return "ru"
    if len(_ES_MARKERS.findall(joined)) >= 2:
        return "es"
    if default != "en" and not re.search(
        r"\b(the|and|appointment|please|thank|hello)\b", joined, re.IGNORECASE
    ):
        return default
    return "en"
