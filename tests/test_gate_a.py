"""Positive and negative tests for Gate A deterministic validators and safe parsers."""

from __future__ import annotations

import json
from pathlib import Path

from src.core.assets import load_asset_bundle
from src.core.gate_a import (
    parse_and_validate_advocate,
    parse_and_validate_judge,
    validate_advocate_brief,
    validate_judge_ruling,
)
from src.core.schemas import (
    AdvocateBrief,
    GroundedPoint,
    JudgeRuling,
    QuestionAnalysis,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _valid_advocate_brief(*, closing_words: int = 20) -> AdvocateBrief:
    closing = " ".join(["word"] * closing_words)
    return AdvocateBrief(
        position=(
            "Jon acted to stop foreseeable mass slaughter "
            "(e.g., after the speech in King's Landing)."
        ),
        arguments=[
            GroundedPoint(
                claim="Daenerys burned the city after surrender.",
                fact_ids=["F2"],
                contains_prediction=False,
                guess_label=None,
            ),
            GroundedPoint(
                claim="Her speech threatened further conquests in the same way.",
                fact_ids=["F4"],
                contains_prediction=True,
                guess_label="Prediction grounded in F4",
            ),
            GroundedPoint(
                claim="No lawful court existed and she refused mercy.",
                fact_ids=["F5", "F6"],
                contains_prediction=False,
                guess_label=None,
            ),
        ],
        strongest_point_against=(
            "Daenerys was unarmed and posed no immediate threat to Jon in the room."
        ),
        rebuttal_to_strongest_point=(
            "Waiting until Drogon took flight again would have eliminated any chance to stop her."
        ),
        doubt="What if Tyrion or Sansa could have negotiated a ceasefire before another attack?",
        closing=closing,
    )


def _valid_judge_ruling(
    mandatory_questions: list[str], *, verdict: str = "NOT JUSTIFIED"
) -> JudgeRuling:
    return JudgeRuling(
        question_analysis=[
            QuestionAnalysis(
                question=q,
                analysis="Careful analytical consideration based on agreed facts.",
            )
            for q in mandatory_questions
        ],
        verdict=verdict,
        main_principle=(
            "Public authority and equal respect for persons prohibit unilateral private execution."
        ),
        reasons=[
            GroundedPoint(
                claim="Daenerys was unarmed and not attacking Jon at the moment of the stabbing.",
                fact_ids=["F6"],
                contains_prediction=False,
                guess_label=None,
            ),
            GroundedPoint(
                claim="Even after atrocities at King's Landing, future harm remained uncertain.",
                fact_ids=["F2", "F4"],
                contains_prediction=True,
                guess_label="Uncertain projection from F4",
            ),
        ],
        strongest_objection=(
            "With institutions collapsed and Drogon under her command, no trial was possible."
        ),
        response_to_objection=(
            "Institutional collapse still does not authorize "
            "secret execution by a trusted subordinate."
        ),
        doubt=(
            "Whether an immediate attack on Winterfell was already ordered "
            "rather than merely threatened."
        ),
    )


def test_advocate_brief_valid_at_exact_120_words() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    jon = bundle.advocates["jon_snow"].data

    brief = _valid_advocate_brief(closing_words=120)
    result = validate_advocate_brief(brief, case, jon)
    assert result.passed is True
    assert result.violations == []


def test_advocate_closing_121_words_fails() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    jon = bundle.advocates["jon_snow"].data

    brief = _valid_advocate_brief(closing_words=121)
    result = validate_advocate_brief(brief, case, jon)
    assert result.passed is False
    assert [v.code for v in result.violations] == ["CLOSING_WORD_LIMIT"]


def test_advocate_position_sentence_counts() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    jon = bundle.advocates["jon_snow"].data

    abbrev_brief = _valid_advocate_brief().model_copy(
        update={"position": "Mr. Snow acted (vs. doing nothing) to prevent further bloodshed."}
    )
    assert validate_advocate_brief(abbrev_brief, case, jon).passed is True

    two_sentence_brief = _valid_advocate_brief().model_copy(
        update={"position": "Jon acted to prevent mass killing. He had no other choice."}
    )
    result = validate_advocate_brief(two_sentence_brief, case, jon)
    assert result.passed is False
    assert [v.code for v in result.violations] == ["POSITION_SENTENCE_COUNT"]


def test_invalid_fact_id_rejected_for_advocate_and_judge() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    jon = bundle.advocates["jon_snow"].data
    kant = bundle.judges["judge_a_kant"].data

    bad_brief = _valid_advocate_brief()
    bad_brief.arguments[1] = bad_brief.arguments[1].model_copy(update={"fact_ids": ["F99"]})
    adv_result = validate_advocate_brief(bad_brief, case, jon)
    assert adv_result.passed is False
    assert adv_result.violations[0].code == "INVALID_FACT_ID"
    assert adv_result.violations[0].field == "arguments[1].fact_ids"

    bad_ruling = _valid_judge_ruling(kant.mandatory_questions)
    bad_ruling.reasons[0] = bad_ruling.reasons[0].model_copy(update={"fact_ids": ["F42"]})
    judge_result = validate_judge_ruling(bad_ruling, case, kant)
    assert judge_result.passed is False
    assert judge_result.violations[0].code == "INVALID_FACT_ID"
    assert judge_result.violations[0].field == "reasons[0].fact_ids"


def test_judge_valid_and_verdict_enum_enforced() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    kant = bundle.judges["judge_a_kant"].data

    valid_ruling = _valid_judge_ruling(kant.mandatory_questions, verdict="NOT JUSTIFIED")
    assert validate_judge_ruling(valid_ruling, case, kant).passed is True

    valid_analytical_ref = valid_ruling.model_copy(
        update={
            "main_principle": (
                "Drawing on Kant's Groundwork, universalizable maxims prohibit secret killing."
            )
        }
    )
    assert validate_judge_ruling(valid_analytical_ref, case, kant).passed is True

    bad_verdict = valid_ruling.model_copy(update={"verdict": "PARTIALLY JUSTIFIED"})
    result = validate_judge_ruling(bad_verdict, case, kant)
    assert result.passed is False
    assert [v.code for v in result.violations] == ["INVALID_VERDICT"]


def test_judge_question_analysis_count_and_nonempty_check() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    kant = bundle.judges["judge_a_kant"].data

    reworded = _valid_judge_ruling([f"Question {i}" for i in range(1, 6)])
    assert validate_judge_ruling(reworded, case, kant).passed is True

    too_few = _valid_judge_ruling(kant.mandatory_questions[:4])
    result = validate_judge_ruling(too_few, case, kant)
    assert result.passed is False
    assert [v.code for v in result.violations] == ["QUESTION_ANALYSIS_COUNT"]


def test_arendt_banned_phrase_rejected() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    arendt = bundle.judges["judge_c_arendt"].data

    bad = _valid_judge_ruling(arendt.mandatory_questions).model_copy(
        update={"strongest_objection": "Critics invoke the Banality   of Evil to excuse obedience."}
    )
    result = validate_judge_ruling(bad, case, arendt)
    assert result.passed is False
    assert [v.code for v in result.violations] == ["BANNED_PHRASE"]


def test_mill_fabricated_numbers_rejected_while_qualitative_passes() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    mill = bundle.judges["judge_b_mill"].data

    qualitative = _valid_judge_ruling(mill.mandatory_questions, verdict="JUSTIFIED").model_copy(
        update={
            "strongest_objection": (
                "More mass killing was very likely given huge numbers already dead."
            )
        }
    )
    assert validate_judge_ruling(qualitative, case, mill).passed is True

    percent_ruling = _valid_judge_ruling(mill.mandatory_questions).model_copy(
        update={"doubt": "If the chance of further destruction were below 90%, the verdict flips."}
    )
    pct_res = validate_judge_ruling(percent_ruling, case, mill)
    assert pct_res.passed is False
    assert pct_res.violations[0].code == "FABRICATED_NUMERIC_PROBABILITY"

    lives_ruling = _valid_judge_ruling(mill.mandatory_questions).model_copy(
        update={
            "response_to_objection": (
                "Saving 500,000 lives outweighed the risk of civil conflict."
            )
        }
    )
    lives_res = validate_judge_ruling(lives_ruling, case, mill)
    assert lives_res.passed is False
    assert lives_res.violations[0].code == "FABRICATED_CASUALTY_COUNT"


def test_thinker_impersonation_rejected() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    kant = bundle.judges["judge_a_kant"].data

    for bad_text in (
        "As Kant, I cannot permit a private killing.",
        "Mill would rule that outcomes settle this.",
        "This represents Arendt's own verdict on power.",
    ):
        ruling = _valid_judge_ruling(kant.mandatory_questions).model_copy(
            update={"response_to_objection": bad_text}
        )
        res = validate_judge_ruling(ruling, case, kant)
        assert res.passed is False
        assert "THINKER_IMPERSONATION" in [v.code for v in res.violations]


def test_hindsight_and_book_entities_scoped_to_trb_js_001() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    trb_case = bundle.canonical_case.data
    custom_case = trb_case.model_copy(update={"case_id": "CUSTOM-CASE-99"})
    jon = bundle.advocates["jon_snow"].data
    arendt = bundle.judges["judge_c_arendt"].data

    hindsight_brief = _valid_advocate_brief().model_copy(
        update={"doubt": "Afterward Bran becomes king and Jon was exiled to the Night's Watch."}
    )
    res_trb = validate_advocate_brief(hindsight_brief, trb_case, jon)
    assert res_trb.passed is False
    assert all(v.code == "HINDSIGHT_LEAK" for v in res_trb.violations)
    assert len(res_trb.violations) == 2

    res_custom = validate_advocate_brief(hindsight_brief, custom_case, jon)
    assert res_custom.passed is True

    book_ruling = _valid_judge_ruling(arendt.mandatory_questions).model_copy(
        update={"doubt": "Compare this to Lady Stoneheart or Young Griff."}
    )
    book_res = validate_judge_ruling(book_ruling, trb_case, arendt)
    assert book_res.passed is False
    assert [v.code for v in book_res.violations] == ["BOOK_ONLY_ENTITY", "BOOK_ONLY_ENTITY"]


def test_safe_parsers_handle_fences_malformed_json_and_schema_errors() -> None:
    bundle = load_asset_bundle(REPO_ROOT)
    case = bundle.canonical_case.data
    jon = bundle.advocates["jon_snow"].data
    kant = bundle.judges["judge_a_kant"].data

    fenced_adv = f"```json\n{json.dumps(_valid_advocate_brief().model_dump())}\n```"
    parsed_adv, adv_res = parse_and_validate_advocate(fenced_adv, case, jon)
    assert parsed_adv is not None
    assert adv_res.passed is True

    judge_json = json.dumps(_valid_judge_ruling(kant.mandatory_questions).model_dump())
    fenced_judge = f"```\n{judge_json}\n```"
    parsed_judge, judge_res = parse_and_validate_judge(fenced_judge, case, kant)
    assert parsed_judge is not None
    assert judge_res.passed is True

    bad_json_adv, bad_json_res = parse_and_validate_advocate("{not valid json", case, jon)
    assert bad_json_adv is None
    assert bad_json_res.passed is False
    assert bad_json_res.violations[0].code == "INVALID_JSON"

    missing_guess_payload = _valid_advocate_brief().model_dump()
    missing_guess_payload["arguments"][1]["guess_label"] = None
    bad_schema_adv, bad_schema_res = parse_and_validate_advocate(
        json.dumps(missing_guess_payload), case, jon
    )
    assert bad_schema_adv is None
    assert bad_schema_res.passed is False
    assert bad_schema_res.violations[0].code == "SCHEMA_VALIDATION_ERROR"

    too_few_reasons = _valid_judge_ruling(kant.mandatory_questions).model_dump()
    too_few_reasons["reasons"] = too_few_reasons["reasons"][:1]
    bad_judge, bad_judge_res = parse_and_validate_judge(json.dumps(too_few_reasons), case, kant)
    assert bad_judge is None
    assert bad_judge_res.passed is False
    assert bad_judge_res.violations[0].code == "SCHEMA_VALIDATION_ERROR"
