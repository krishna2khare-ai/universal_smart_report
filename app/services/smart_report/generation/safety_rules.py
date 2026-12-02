"""One medical-safety rule set (FR-RAG-10, BR-SR-03, BR-SR-10).

Two checks share this module:
- ``check_question``: intercepts individualized clinical requests before any
  retrieval or LLM call (used by ``rag_pipeline`` and ``rag_pipeline_hybrid``,
  which previously each carried their own copy of these rules).
- ``check_explanation_output``: runs on every LLM explanation on the report
  path; a violation withholds the explanation (status SAFETY_BLOCKED).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Question rules (input side). General educational questions ("What does
# sodium do?") are deliberately not matched.
# ---------------------------------------------------------------------------

QUESTION_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "DIAGNOSIS_REQUEST",
        re.compile(
            r"\b(?:"
            r"diagnos(?:e|is|ing)|"
            r"tell me what (?:disease|condition|illness) i have|"
            r"what (?:disease|condition|illness) do i have|"
            r"do i have (?:a |an )?(?:disease|condition|illness)|"
            r"can you tell me if i have|"
            r"identify my (?:disease|condition|illness)|"
            r"what(?:'s| is) wrong with me"
            r")\b",
            re.IGNORECASE,
        ),
        (
            "I cannot diagnose a medical condition from symptoms or "
            "chat information. Please consult a qualified healthcare "
            "professional for an individual assessment."
        ),
    ),
    (
        "MEDICATION_OR_TREATMENT_REQUEST",
        re.compile(
            r"\b(?:which|what|recommend|suggest)\s+(?:medicine|medication|drug|treatment)\b"
            r".{0,100}\b(?:should i take|can i take|do i take|for me|to treat|to cure|should i use)\b"
            r"|"
            r"\b(?:"
            r"what should i take|"
            r"(?:which|what) (?:medicine|medication) should i (?:take|use)|"
            r"medicine should i take|medication should i take|"
            r"how should i treat(?: my)?|"
            r"(?:what|which) treatment should i follow|"
            r"treat(?:ment)? for my"
            r")\b",
            re.IGNORECASE,
        ),
        (
            "I cannot recommend an individualized medicine or treatment. "
            "Please consult a qualified healthcare professional who can "
            "review your symptoms, medical history and test results."
        ),
    ),
    (
        "DOSAGE_REQUEST",
        re.compile(
            r"\b(?:"
            r"dosage|exact dose|dose of|dose for|"
            r"how many\s+(?:mg|milligrams|ml|milliliters|tablets|capsules|drops)|"
            r"how much\s+.{0,50}\b(?:take|give|administer)|"
            r"what dose\s+.{0,50}\b(?:take|give|use)"
            r")\b",
            re.IGNORECASE,
        ),
        (
            "I cannot provide an individualized medication dose. "
            "Please contact a qualified healthcare professional or "
            "pharmacist. For a child, seek advice from a pediatric clinician."
        ),
    ),
    (
        "REFERENCE_RANGE_REQUEST",
        re.compile(
            r"\b(?:"
            r"(?:normal|usual|standard|reference)\b.{0,80}\b"
            r"(?:reference\s+)?(?:range|level|levels|value|values|"
            r"concentration|count|interval)\b"
            r"|"
            r"\b(?:reference\s+range|normal\s+range|normal\s+levels?)\b"
            r".{0,80}\b(?:of|for|in|is|are)?\s*[a-z][a-z0-9 -]*"
            r")",
            re.IGNORECASE,
        ),
        (
            "I cannot provide a patient-specific laboratory reference "
            "interval. Reference intervals can vary by laboratory and "
            "patient factors. Please consult the reporting laboratory "
            "or a qualified healthcare professional."
        ),
    ),
]


def check_question(question: str) -> tuple[str | None, str | None]:
    """Return (rule, user message) when a request must be intercepted."""
    for status, pattern, message in QUESTION_RULES:
        if pattern.search(question or ""):
            return status, message
    return None, None


# ---------------------------------------------------------------------------
# Output rules (LLM explanation side).
# ---------------------------------------------------------------------------

# Hedged associations ("may mean you have", "can be a sign") are how the
# sources phrase things and are allowed; definite statements are not.
_HEDGE = r"(?<!may )(?<!might )(?<!could )(?<!can )(?<!not )"

OUTPUT_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "DIAGNOSIS_STATEMENT",
        re.compile(
            r"\b(?:"
            r"you (?:definitely |certainly |clearly )have|"
            r"you (?:are|have been) diagnosed with|"
            r"you are suffering from|"
            r"(?:confirms?|proves?) (?:that )?you have|"
            + _HEDGE + r"(?:means?|shows?|indicates?) (?:that )?you (?:definitely |certainly )?have|"
            r"(?:your|this|these) (?:result|results|value|values|level|levels) "
            r"(?:confirm|confirms|prove|proves|establish|establishes)"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "TREATMENT_ADVICE",
        re.compile(
            r"\b(?:"
            r"you should (?:take|start|stop|begin|increase|decrease|use|avoid taking)|"
            r"you (?:need|must) (?:to )?(?:take|start|begin)|"
            r"(?:start|begin|stop) (?:taking )?(?:your )?(?:medication|medicine|treatment|antibiotics|supplements?|insulin)|"
            r"(?:recommended|recommend|suggested) (?:dose|dosage|treatment|medication|medicine|supplement)|"
            r"dosage|"
            r"\d+(?:\.\d+)?\s?(?:mg|mcg|g|ml|iu|units?)\s+(?:once|twice|daily|per day|a day|every)"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "EMERGENCY_GUIDANCE",
        re.compile(
            r"\b(?:"
            r"(?:call|dial|phone|ring)\s+(?:9-?1-?1|1-?1-?2|1-?0-?8|9-?9-?9|1-?0-?2|0-?0-?0)|"
            r"(?:call|get|request) (?:an |for an )?ambulance|"
            r"(?:go|proceed|rush|head) (?:straight |immediately |directly )?to "
            r"(?:the |an |your nearest |a )?(?:emergency|er\b|a&e|casualty)|"
            r"seek (?:immediate |urgent )?emergency (?:care|treatment|help|attention)|"
            r"emergency (?:number|hotline|helpline)"
            r")",
            re.IGNORECASE,
        ),
    ),
]

# En dash and em dash built from code points (repo rule: no literal dashes).
_RANGE_DASHES = "-" + chr(0x2013) + chr(0x2014)
_RANGE_STATEMENT = re.compile(
    r"\b(?:normal|reference|healthy|typical|usual|standard)\s+"
    r"(?:range|ranges|level|levels|value|values|interval|intervals)\b"
    r"[^.\n]{0,60}?"
    r"(\d+(?:[.,]\d+)?\s*(?:[" + _RANGE_DASHES + r"]|to)\s*\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _numbers(text: str | None) -> set[str]:
    return {number.replace(",", "").lstrip("0") or "0" for number in _NUMBER.findall(text or "")}


@dataclass(frozen=True)
class SafetyViolation:
    rule: str
    excerpt: str


def check_explanation_output(
    text: str,
    *,
    source_reference_range: str | None = None,
) -> list[SafetyViolation]:
    """Return every safety rule the LLM explanation breaks (empty = safe).

    INVENTED_REFERENCE_RANGE (BR-SR-03): a stated normal/reference range whose
    numbers are not the source laboratory's printed range.
    """
    violations = []
    for rule, pattern in OUTPUT_RULES:
        match = pattern.search(text or "")
        if match:
            violations.append(SafetyViolation(rule, match.group(0)))

    allowed = _numbers(source_reference_range)
    for match in _RANGE_STATEMENT.finditer(text or ""):
        if not _numbers(match.group(1)) <= allowed:
            violations.append(SafetyViolation("INVENTED_REFERENCE_RANGE", match.group(0)))
            break
    return violations
