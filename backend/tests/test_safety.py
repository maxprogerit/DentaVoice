import pytest

from app.agent.definition import AgentDefinition
from app.agent.safety import check, normalize


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("My face is swollen and the pain is unbearable", "emergency"),
        ("I can't breathe properly since the extraction", "emergency"),
        ("My gum won't stop bleeding", "emergency"),
        ("My son got hit in the mouth playing hockey and a tooth is knocked out", "emergency"),
        ("I have a fever and my tooth hurts", "emergency"),
        ("Should I take ibuprofen for this?", "clinical_question"),
        ("How much amoxicillin can I take?", "clinical_question"),
        ("Tengo la cara hinchada y mucho dolor", "emergency"),
        ("No puedo respirar bien", "emergency"),
        ("¿Puedo tomar ibuprofeno?", "clinical_question"),
        ("У меня опухла щека и сильно болит зуб", "emergency"),
        ("Кровь не останавливается после удаления", "emergency"),
        ("Можно ли принять ибупрофен?", "clinical_question"),
    ],
)
def test_rules_fire(definition: AgentDefinition, text: str, reason: str) -> None:
    hit = check(definition, text)
    assert hit is not None, text
    assert hit.reason == reason


@pytest.mark.parametrize(
    "text",
    [
        "I'd like to book a cleaning next Tuesday",
        "Do you take Delta Dental insurance?",
        "Can I take the first available slot?",
        "Quisiera una cita para una limpieza",
        "Хочу записаться на чистку зубов",
        "What are your hours on Saturday?",
    ],
)
def test_rules_do_not_fire_on_routine_requests(definition: AgentDefinition, text: str) -> None:
    assert check(definition, text) is None


def test_normalize_keeps_cyrillic_and_strips_latin_accents() -> None:
    assert normalize("¿Qué HORA?  ") == "¿que hora?"
    assert normalize("Йод и ёлка") == "йод и ёлка"
