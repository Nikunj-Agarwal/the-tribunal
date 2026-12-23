"""Turn 1 asset, role, and schema validation tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.core.schemas import (
    AdvocateBrief,
    AdvocateRole,
    ChargeSheet,
    GroundedPoint,
    JudgeRole,
    JudgeRuling,
    ModelsConfig,
)
from src.scripts.validate_assets import validate_all_assets

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_validate_all_assets_succeeds() -> None:
    results = validate_all_assets(REPO_ROOT)
    assert len(results) == 9


def test_canonical_case_facts_f1_to_f8() -> None:
    raw = json.loads(
        (REPO_ROOT / "assets" / "cases" / "trb-js-001.json").read_text(encoding="utf-8")
    )
    case = ChargeSheet.model_validate(raw)
    assert case.case_id == "TRB-JS-001"
    assert [fact.id for fact in case.agreed_facts] == [f"F{i}" for i in range(1, 9)]
    assert len(case.open_questions) == 6
    assert case.allowed_verdicts == ["JUSTIFIED", "NOT JUSTIFIED"]


def test_advocates_disable_blind_spot_injection_and_grey_worm_has_hindsight_guard() -> None:
    advocate_dir = REPO_ROOT / "assets" / "roles" / "advocates"
    roles: dict[str, AdvocateRole] = {}
    for path in sorted(advocate_dir.glob("*.json")):
        role = AdvocateRole.model_validate(json.loads(path.read_text(encoding="utf-8")))
        assert role.inject_blind_spots_into_prompt is False
        assert len(role.blind_spots) >= 1
        roles[role.role_id] = role

    assert set(roles.keys()) == {"jon_snow", "tyrion_lannister", "daenerys_targaryen", "grey_worm"}
    assert roles["grey_worm"].hindsight_guard_note is not None
    assert "standing" in roles["grey_worm"].hindsight_guard_note.lower()


def test_judges_and_arendt_banned_phrase() -> None:
    judge_dir = REPO_ROOT / "assets" / "roles" / "judges"
    judges: dict[str, JudgeRole] = {}
    for path in sorted(judge_dir.glob("*.json")):
        judge = JudgeRole.model_validate(json.loads(path.read_text(encoding="utf-8")))
        assert len(judge.books) == 3
        assert len(judge.mandatory_questions) == 5
        judges[judge.role_id] = judge

    assert set(judges.keys()) == {"judge_a_kant", "judge_b_mill", "judge_c_arendt"}
    assert "banality of evil" in [
        phrase.lower() for phrase in judges["judge_c_arendt"].hard_rules.banned_phrases
    ]
    assert judges["judge_b_mill"].hard_rules.forbid_fabricated_numbers is True


def test_models_config_presets_and_budget() -> None:
    cfg = ModelsConfig.model_validate(
        json.loads((REPO_ROOT / "config" / "models.json").read_text(encoding="utf-8"))
    )
    assert set(cfg.presets.keys()) == {"free", "economy", "frontier_judges", "diverse_panel"}
    free_preset = cfg.presets["free"]
    for selection, timeout_s in (
        (free_preset.advocate, 75),
        (free_preset.judge, 75),
        (free_preset.gate_b_auditor, 60),
    ):
        assert selection.primary == "openrouter/free"
        assert selection.fallback == "z-ai/glm-5.3:free"
        assert selection.reasoning_effort == "low"
        assert selection.timeout_s == timeout_s
    frontier = cfg.presets["frontier_judges"]
    assert frontier.advocate.reasoning_effort is None
    assert frontier.judge.reasoning_effort is None
    # Version 1 and Version 2 share these limits; 4096 tokens and 45s starved agents (ADR-011).
    economy = cfg.presets["economy"]
    for selection, max_tokens, timeout_s in (
        (economy.advocate, 6144, 60),
        (economy.judge, 8192, 75),
    ):
        assert selection.reasoning_effort == "low"
        assert selection.reasoning_max_tokens is None
        assert selection.max_tokens == max_tokens
        assert selection.timeout_s == timeout_s
    for preset in cfg.presets.values():
        # Reasoning and the JSON audit share max_tokens; 4096 was not enough for both (ADR-010).
        assert preset.gate_b_auditor.max_tokens == 6144
        assert preset.gate_b_auditor.timeout_s is not None
        assert preset.gate_b_auditor.timeout_s >= 60
        assert preset.gate_b_auditor.reasoning_effort == "low"
        assert preset.gate_b_auditor.reasoning_max_tokens is None
    assert cfg.budget.max_run_cost_usd == 0.15
    assert cfg.budget.daily_system_cap_usd == 1.00
    assert cfg.budget.lifetime_system_cap_usd == 4.00
    assert cfg.budget.alert_pct == 80


def test_judge_ruling_field_order_puts_question_analysis_before_verdict() -> None:
    fields = list(JudgeRuling.model_fields.keys())
    assert fields.index("question_analysis") < fields.index("verdict")


def test_grounded_point_requires_guess_label_when_prediction_true() -> None:
    with pytest.raises(ValidationError):
        GroundedPoint(
            claim="Daenerys will attack Winterfell next.",
            fact_ids=["F4"],
            contains_prediction=True,
            guess_label=None,
        )

    valid = GroundedPoint(
        claim="Daenerys will attack Winterfell next.",
        fact_ids=["F4"],
        contains_prediction=True,
        guess_label="Prediction based on F4 and F5",
    )
    assert valid.contains_prediction is True


def test_advocate_brief_requires_exactly_three_arguments() -> None:
    point = GroundedPoint(
        claim="Claim grounded in F1.",
        fact_ids=["F1"],
        contains_prediction=False,
        guess_label=None,
    )
    with pytest.raises(ValidationError):
        AdvocateBrief(
            position="One sentence.",
            arguments=[point, point],
            strongest_point_against="Point against.",
            rebuttal_to_strongest_point="Rebuttal.",
            doubt="One doubt.",
            closing="Short closing.",
        )
