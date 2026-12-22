"""Deterministic Gate A schema, grounding, length, and content validators."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from src.core.schemas import (
    AdvocateBrief,
    AdvocateRole,
    ChargeSheet,
    GroundedPoint,
    JudgeRole,
    JudgeRuling,
    StrictBaseModel,
)

TModel = TypeVar("TModel", bound=BaseModel)

MAX_ADVOCATE_CLOSING_WORDS = 120

_ABBREVIATION_RE = re.compile(
    r"\b(?:e\.g|i\.e|etc|vs|mr|mrs|ms|dr|prof|sr|jr|st|no|fig|vol|approx|u\.s|u\.k)\.",
    re.IGNORECASE,
)
_INITIALS_RE = re.compile(r"\b(?:[A-Za-z]\.){2,}")
_SENTENCE_SPLIT_RE = re.compile(
    r"\n+|(?<=[.!?])[\"'\)\]]*\s+(?=[\"'\(\[]*[A-Z0-9])"
)

_THINKER_IMPERSONATION_RE = re.compile(
    r"\b(?:"
    r"as\s+(?:immanuel\s+)?kant"
    r"|as\s+(?:john\s+stuart\s+)?mill"
    r"|as\s+(?:hannah\s+)?arendt"
    r"|speaking\s+as\s+(?:kant|mill|arendt)"
    r"|i\s+am\s+(?:kant|mill|arendt)"
    r"|(?:kant|mill|arendt)\s+would\s+(?:decide|rule)"
    r"|(?:kant|mill|arendt)['’]?s\s+own\s+verdict"
    r")\b",
    re.IGNORECASE,
)

_FABRICATED_PERCENT_RE = re.compile(
    r"\b\d+(?:\.\d+)?(?:\s*%|\s+percent\b)",
    re.IGNORECASE,
)
_FABRICATED_COUNT_RE = re.compile(
    r"\b(?:\d{1,3}(?:,\d{3})+|\d{3,})\s+"
    r"(?:lives|deaths|people|casualties|soldiers|citizens|civilians|innocents|dead)\b",
    re.IGNORECASE,
)

_TRB_HINDSIGHT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bran becomes king", re.compile(r"\bbran\s+becomes\s+king\b", re.IGNORECASE)),
    ("bran the broken", re.compile(r"\bbran\s+the\s+broken\b", re.IGNORECASE)),
    ("drogon melts", re.compile(r"\bdrogon\s+melts\b", re.IGNORECASE)),
    ("melted the iron throne", re.compile(r"\bmelted\s+the\s+iron\s+throne\b", re.IGNORECASE)),
    (
        "exiled to the night's watch",
        re.compile(r"\bexiled\s+to\s+the\s+night['’]?s\s+watch\b", re.IGNORECASE),
    ),
)

_TRB_BOOK_ONLY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("lady stoneheart", re.compile(r"\blady\s+stoneheart\b", re.IGNORECASE)),
    ("young griff", re.compile(r"\byoung\s+griff\b", re.IGNORECASE)),
    ("faegon", re.compile(r"\bfaegon\b", re.IGNORECASE)),
)

_FENCE_OPEN_RE = re.compile(r"^\s*```(?:json)?\s*\n?", re.IGNORECASE)
_FENCE_CLOSE_RE = re.compile(r"\n?\s*```\s*$")


class GateAViolation(StrictBaseModel):
    """Single deterministic validation violation."""

    code: str
    field: str
    message: str


class GateAResult(StrictBaseModel):
    """Structured outcome of deterministic Gate A validation."""

    passed: bool
    violations: list[GateAViolation]
    checks_run: list[str]


def _count_sentences(text: str) -> int:
    """Count sentences using abbreviation-aware boundary detection."""
    cleaned = text.strip()
    if not cleaned:
        return 0
    masked = cleaned.replace("...", "<ELLIPSIS>").replace("\u2026", "<ELLIPSIS>")
    masked = _ABBREVIATION_RE.sub(lambda m: m.group(0).replace(".", "<DOT>"), masked)
    masked = _INITIALS_RE.sub(lambda m: m.group(0).replace(".", "<DOT>"), masked)
    parts = [part.strip() for part in _SENTENCE_SPLIT_RE.split(masked) if part.strip()]
    return len(parts)


def _compile_phrase_regex(phrase: str) -> re.Pattern[str]:
    tokens = [re.escape(part) for part in phrase.split()]
    return re.compile(r"\b" + r"\s+".join(tokens) + r"\b", re.IGNORECASE)


def _validate_grounded_points(
    points: Sequence[GroundedPoint],
    field_prefix: str,
    valid_fact_ids: set[str],
    violations: list[GateAViolation],
) -> None:
    """Verify fact ID membership and prediction labels across arguments or reasons."""
    for idx, point in enumerate(points):
        if not point.fact_ids:
            violations.append(
                GateAViolation(
                    code="MISSING_FACT_IDS",
                    field=f"{field_prefix}[{idx}].fact_ids",
                    message="Each grounded point must cite at least 1 agreed fact ID.",
                )
            )
        unknown_ids = [fid for fid in point.fact_ids if fid not in valid_fact_ids]
        if unknown_ids:
            violations.append(
                GateAViolation(
                    code="INVALID_FACT_ID",
                    field=f"{field_prefix}[{idx}].fact_ids",
                    message=(
                        f"Unknown fact IDs {unknown_ids}; valid IDs are {sorted(valid_fact_ids)}."
                    ),
                )
            )
        if point.contains_prediction and (
            point.guess_label is None or not point.guess_label.strip()
        ):
            violations.append(
                GateAViolation(
                    code="MISSING_GUESS_LABEL",
                    field=f"{field_prefix}[{idx}].guess_label",
                    message="guess_label must be non-empty when contains_prediction is true.",
                )
            )


def _check_hindsight_and_book_entities(
    text_fields: Sequence[tuple[str, str]],
    case_id: str,
    violations: list[GateAViolation],
) -> None:
    """Scan output text fields for TRB-JS-001 post-stabbing hindsight and book-only terms."""
    if case_id != "TRB-JS-001":
        return

    for field_name, content in text_fields:
        for label, pattern in _TRB_HINDSIGHT_PATTERNS:
            if pattern.search(content):
                violations.append(
                    GateAViolation(
                        code="HINDSIGHT_LEAK",
                        field=field_name,
                        message=(
                            f"Disallowed post-stabbing hindsight reference detected: '{label}'."
                        ),
                    )
                )
        for label, pattern in _TRB_BOOK_ONLY_PATTERNS:
            if pattern.search(content):
                violations.append(
                    GateAViolation(
                        code="BOOK_ONLY_ENTITY",
                        field=field_name,
                        message=f"Disallowed book-only entity detected: '{label}'.",
                    )
                )


def _iter_advocate_text_fields(brief: AdvocateBrief) -> list[tuple[str, str]]:
    fields: list[tuple[str, str]] = [("position", brief.position)]
    for idx, arg in enumerate(brief.arguments):
        fields.append((f"arguments[{idx}].claim", arg.claim))
        if arg.guess_label:
            fields.append((f"arguments[{idx}].guess_label", arg.guess_label))
    fields.extend(
        [
            ("strongest_point_against", brief.strongest_point_against),
            ("rebuttal_to_strongest_point", brief.rebuttal_to_strongest_point),
            ("doubt", brief.doubt),
            ("closing", brief.closing),
        ]
    )
    return fields


def _iter_judge_text_fields(ruling: JudgeRuling) -> list[tuple[str, str]]:
    fields: list[tuple[str, str]] = []
    for idx, qa in enumerate(ruling.question_analysis):
        fields.append((f"question_analysis[{idx}].question", qa.question))
        fields.append((f"question_analysis[{idx}].analysis", qa.analysis))
    fields.append(("main_principle", ruling.main_principle))
    for idx, reason in enumerate(ruling.reasons):
        fields.append((f"reasons[{idx}].claim", reason.claim))
        if reason.guess_label:
            fields.append((f"reasons[{idx}].guess_label", reason.guess_label))
    fields.extend(
        [
            ("strongest_objection", ruling.strongest_objection),
            ("response_to_objection", ruling.response_to_objection),
            ("doubt", ruling.doubt),
        ]
    )
    return fields


def validate_advocate_brief(
    brief: AdvocateBrief,
    charge_sheet: ChargeSheet,
    role: AdvocateRole,
) -> GateAResult:
    """Run all deterministic Gate A checks on a parsed AdvocateBrief."""
    _ = role  # Role kept in signature for parity and future role-scoped Gate A checks.
    violations: list[GateAViolation] = []
    checks_run = [
        "position_single_sentence",
        "arguments_count_and_fact_grounding",
        "closing_word_limit",
        "trb_js_001_hindsight_and_book_filter",
    ]

    sentence_count = _count_sentences(brief.position)
    if sentence_count != 1:
        violations.append(
            GateAViolation(
                code="POSITION_SENTENCE_COUNT",
                field="position",
                message=f"position must be exactly 1 sentence (found {sentence_count}).",
            )
        )

    if len(brief.arguments) != 3:
        violations.append(
            GateAViolation(
                code="ARGUMENTS_COUNT",
                field="arguments",
                message=f"arguments must contain exactly 3 items (found {len(brief.arguments)}).",
            )
        )

    valid_fact_ids = {fact.id for fact in charge_sheet.agreed_facts}
    _validate_grounded_points(brief.arguments, "arguments", valid_fact_ids, violations)

    word_count = len(brief.closing.split())
    if word_count > MAX_ADVOCATE_CLOSING_WORDS:
        violations.append(
            GateAViolation(
                code="CLOSING_WORD_LIMIT",
                field="closing",
                message=(
                    f"closing exceeds {MAX_ADVOCATE_CLOSING_WORDS} words "
                    f"(found {word_count} words)."
                ),
            )
        )

    _check_hindsight_and_book_entities(
        _iter_advocate_text_fields(brief),
        charge_sheet.case_id,
        violations,
    )

    return GateAResult(
        passed=len(violations) == 0,
        violations=violations,
        checks_run=checks_run,
    )


def validate_judge_ruling(
    ruling: JudgeRuling,
    charge_sheet: ChargeSheet,
    role: JudgeRole,
) -> GateAResult:
    """Run all deterministic Gate A checks on a parsed JudgeRuling."""
    violations: list[GateAViolation] = []
    checks_run = [
        "verdict_allowed",
        "question_analysis_completeness",
        "reasons_count_and_fact_grounding",
        "hard_rules_banned_phrases",
        "hard_rules_thinker_impersonation",
        "hard_rules_fabricated_numbers",
        "trb_js_001_hindsight_and_book_filter",
    ]

    if ruling.verdict not in charge_sheet.allowed_verdicts:
        violations.append(
            GateAViolation(
                code="INVALID_VERDICT",
                field="verdict",
                message=(
                    f"verdict {json.dumps(ruling.verdict, ensure_ascii=True)} is not in "
                    "allowed_verdicts "
                    f"{json.dumps(charge_sheet.allowed_verdicts, ensure_ascii=True)}."
                ),
            )
        )

    expected_q_count = len(role.mandatory_questions)
    if len(ruling.question_analysis) != expected_q_count:
        violations.append(
            GateAViolation(
                code="QUESTION_ANALYSIS_COUNT",
                field="question_analysis",
                message=(
                    f"question_analysis must contain {expected_q_count} entries "
                    f"(found {len(ruling.question_analysis)})."
                ),
            )
        )
    for idx, qa in enumerate(ruling.question_analysis):
        if not qa.question.strip():
            violations.append(
                GateAViolation(
                    code="EMPTY_QUESTION_TEXT",
                    field=f"question_analysis[{idx}].question",
                    message="Question text must be non-empty.",
                )
            )
        if not qa.analysis.strip():
            violations.append(
                GateAViolation(
                    code="EMPTY_QUESTION_ANALYSIS",
                    field=f"question_analysis[{idx}].analysis",
                    message="Question analysis must be non-empty.",
                )
            )

    if len(ruling.reasons) < 2:
        violations.append(
            GateAViolation(
                code="REASONS_COUNT",
                field="reasons",
                message=f"reasons must contain at least 2 items (found {len(ruling.reasons)}).",
            )
        )

    valid_fact_ids = {fact.id for fact in charge_sheet.agreed_facts}
    _validate_grounded_points(ruling.reasons, "reasons", valid_fact_ids, violations)

    text_fields = _iter_judge_text_fields(ruling)

    if role.hard_rules.banned_phrases:
        for phrase in role.hard_rules.banned_phrases:
            pattern = _compile_phrase_regex(phrase)
            for field_name, content in text_fields:
                if pattern.search(content):
                    violations.append(
                        GateAViolation(
                            code="BANNED_PHRASE",
                            field=field_name,
                            message=f"Banned phrase detected for {role.role_id}: '{phrase}'.",
                        )
                    )

    if role.hard_rules.reject_thinker_impersonation:
        for field_name, content in text_fields:
            match = _THINKER_IMPERSONATION_RE.search(content)
            if match:
                violations.append(
                    GateAViolation(
                        code="THINKER_IMPERSONATION",
                        field=field_name,
                        message=f"Thinker impersonation is forbidden: '{match.group(0)}'.",
                    )
                )

    if role.hard_rules.forbid_fabricated_numbers:
        for field_name, content in text_fields:
            pct_match = _FABRICATED_PERCENT_RE.search(content)
            if pct_match:
                violations.append(
                    GateAViolation(
                        code="FABRICATED_NUMERIC_PROBABILITY",
                        field=field_name,
                        message=(
                            f"Fabricated percentage '{pct_match.group(0)}' is forbidden; "
                            "describe likelihoods qualitatively in words."
                        ),
                    )
                )
            count_match = _FABRICATED_COUNT_RE.search(content)
            if count_match:
                violations.append(
                    GateAViolation(
                        code="FABRICATED_CASUALTY_COUNT",
                        field=field_name,
                        message=(
                            f"Fabricated numeric casualty count '{count_match.group(0)}' is "
                            "forbidden; do not invent big guessed numbers."
                        ),
                    )
                )

    _check_hindsight_and_book_entities(text_fields, charge_sheet.case_id, violations)

    return GateAResult(
        passed=len(violations) == 0,
        violations=violations,
        checks_run=checks_run,
    )


def _strip_json_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        stripped = _FENCE_OPEN_RE.sub("", stripped, count=1)
        stripped = _FENCE_CLOSE_RE.sub("", stripped, count=1)
    return stripped.strip()


def _parse_model_json(
    raw_text: str,
    model_cls: type[TModel],
) -> tuple[TModel | None, list[GateAViolation]]:
    cleaned = _strip_json_fences(raw_text)
    if not cleaned:
        return None, [
            GateAViolation(
                code="INVALID_JSON",
                field="raw_text",
                message="Empty response; expected a valid JSON object.",
            )
        ]

    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return None, [
            GateAViolation(
                code="INVALID_JSON",
                field="raw_text",
                message=f"Malformed JSON: {exc.msg} (line {exc.lineno}, column {exc.colno}).",
            )
        ]
    except (ValueError, RecursionError) as exc:
        # json.loads raises these for oversized integers and pathologically deep nesting.
        return None, [
            GateAViolation(
                code="INVALID_JSON",
                field="raw_text",
                message=(
                    f"Unparseable JSON ({type(exc).__name__}): numbers must be short and "
                    "nesting must match the required schema."
                ),
            )
        ]

    try:
        parsed = model_cls.model_validate(payload)
    except ValidationError as exc:
        violations = [
            GateAViolation(
                code="SCHEMA_VALIDATION_ERROR",
                field=".".join(str(part) for part in err["loc"]) or "root",
                message=err["msg"],
            )
            for err in exc.errors()
        ]
        return None, violations

    return parsed, []


def parse_and_validate_advocate(
    raw_text: str,
    charge_sheet: ChargeSheet,
    role: AdvocateRole,
) -> tuple[AdvocateBrief | None, GateAResult]:
    """Safely parse raw model text into AdvocateBrief and run Gate A validation."""
    parsed, parse_violations = _parse_model_json(raw_text, AdvocateBrief)
    if parsed is None:
        return None, GateAResult(
            passed=False,
            violations=parse_violations,
            checks_run=["json_parse", "schema_validation"],
        )

    result = validate_advocate_brief(parsed, charge_sheet, role)
    return parsed, GateAResult(
        passed=result.passed,
        violations=result.violations,
        checks_run=["json_parse", "schema_validation", *result.checks_run],
    )


def parse_and_validate_judge(
    raw_text: str,
    charge_sheet: ChargeSheet,
    role: JudgeRole,
) -> tuple[JudgeRuling | None, GateAResult]:
    """Safely parse raw model text into JudgeRuling and run Gate A validation."""
    parsed, parse_violations = _parse_model_json(raw_text, JudgeRuling)
    if parsed is None:
        return None, GateAResult(
            passed=False,
            violations=parse_violations,
            checks_run=["json_parse", "schema_validation"],
        )

    result = validate_judge_ruling(parsed, charge_sheet, role)
    return parsed, GateAResult(
        passed=result.passed,
        violations=result.violations,
        checks_run=["json_parse", "schema_validation", *result.checks_run],
    )
