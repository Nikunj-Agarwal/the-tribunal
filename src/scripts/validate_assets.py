"""Validate canonical case, role profiles, and model configuration against Pydantic schemas."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from src.core.schemas import (
    AdvocateRole,
    ChargeSheet,
    JudgeRole,
    ModelPreset,
    ModelsConfig,
    ModelSelection,
)

TModel = TypeVar("TModel", bound=BaseModel)

EXPECTED_ADVOCATES = frozenset(
    {"jon_snow", "tyrion_lannister", "daenerys_targaryen", "grey_worm"}
)
EXPECTED_JUDGES = frozenset({"judge_a_kant", "judge_b_mill", "judge_c_arendt"})
EXPECTED_PRESETS = frozenset({"free", "economy", "frontier_judges", "diverse_panel"})
EXPECTED_ROLES = EXPECTED_ADVOCATES | EXPECTED_JUDGES
# The asset pack's "Two versions": one LLM for all 7 participants, or 7 LLMs.
VERSION_1_PRESET = "economy"
VERSION_2_PRESET = "diverse_panel"


def _load_and_validate(path: Path, model_cls: type[TModel]) -> TModel:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return model_cls.model_validate(raw)


def participant_selections(preset: ModelPreset) -> dict[str, ModelSelection]:
    """Return the model settings each of the 7 participants resolves to in ``preset``."""
    return {
        role_id: preset.role_overrides.get(
            role_id, preset.advocate if role_id in EXPECTED_ADVOCATES else preset.judge
        )
        for role_id in sorted(EXPECTED_ROLES)
    }


def _non_model_settings(selection: ModelSelection) -> dict[str, object]:
    return selection.model_dump(exclude={"primary", "fallback"})


def check_two_versions(models_cfg: ModelsConfig) -> None:
    """Raise unless Version 1 uses 1 LLM, Version 2 uses 7, and nothing else differs."""
    version_1 = models_cfg.presets[VERSION_1_PRESET]
    version_2 = models_cfg.presets[VERSION_2_PRESET]
    same_llm = participant_selections(version_1)
    seven_llms = participant_selections(version_2)

    models = {slug for s in same_llm.values() for slug in (s.primary, s.fallback)}
    if len(models) != 1:
        raise ValueError(f"Version 1 must use one LLM, fallbacks included; got {sorted(models)}")

    owners: dict[str, str] = {}
    for role_id, selection in seven_llms.items():
        for slug in {selection.primary, selection.fallback}:
            if slug in owners:
                raise ValueError(f"Version 2: {role_id} and {owners[slug]} can both use {slug}")
            owners[slug] = role_id
    auditor = version_2.gate_b_auditor
    if owners.keys() & {auditor.primary, auditor.fallback}:
        raise ValueError("Version 2: the auditor must not share a model with any participant")

    if version_1.gate_b_auditor != auditor:
        raise ValueError("Version 1 and Version 2 must use the same Gate B auditor settings")
    for role_id in same_llm:
        if _non_model_settings(same_llm[role_id]) != _non_model_settings(seven_llms[role_id]):
            raise ValueError(f"{role_id}: only the model may differ between Version 1 and 2")


def check_model_presets(models_cfg: ModelsConfig) -> None:
    """Raise if a required preset is missing or a preset would route roles wrongly."""
    missing_presets = sorted(EXPECTED_PRESETS - models_cfg.presets.keys())
    if missing_presets:
        raise ValueError(f"missing required presets {missing_presets}")
    for name, preset in models_cfg.presets.items():
        # A misspelled role would silently fall back to the stage default.
        unknown_roles = sorted(preset.role_overrides.keys() - EXPECTED_ROLES)
        if unknown_roles:
            raise ValueError(f"preset {name}: unknown role_overrides {unknown_roles}")

    panel = models_cfg.presets["diverse_panel"]
    unassigned = sorted(EXPECTED_ROLES - panel.role_overrides.keys())
    if unassigned:
        raise ValueError(f"preset diverse_panel: roles without their own model {unassigned}")
    primaries = {selection.primary for selection in panel.role_overrides.values()}
    if len(primaries) != len(EXPECTED_ROLES):
        raise ValueError("preset diverse_panel: every role needs a different primary model")
    if panel.gate_b_auditor.primary in primaries:
        raise ValueError("preset diverse_panel: the auditor must not also be an agent's model")
    check_two_versions(models_cfg)


def validate_all_assets(repo_root: Path | None = None) -> list[str]:
    """Validate all Tribunal JSON assets and return summary lines; raises on failure."""
    root = repo_root if repo_root is not None else Path(__file__).resolve().parents[2]
    validated: list[str] = []

    case_path = root / "assets" / "cases" / "trb-js-001.json"
    case = _load_and_validate(case_path, ChargeSheet)
    if case.case_id != "TRB-JS-001":
        raise ValueError(f"{case_path}: expected case_id TRB-JS-001, got {case.case_id}")
    expected_facts = [f"F{i}" for i in range(1, 9)]
    actual_facts = [fact.id for fact in case.agreed_facts]
    if actual_facts != expected_facts:
        raise ValueError(f"{case_path}: expected facts {expected_facts}, got {actual_facts}")
    validated.append(
        f"PASS ChargeSheet: {case_path.relative_to(root)} ({len(case.agreed_facts)} facts)"
    )

    advocate_dir = root / "assets" / "roles" / "advocates"
    advocate_files = sorted(advocate_dir.glob("*.json"))
    seen_advocates: set[str] = set()
    for path in advocate_files:
        role = _load_and_validate(path, AdvocateRole)
        if role.inject_blind_spots_into_prompt is not False:
            raise ValueError(f"{path}: inject_blind_spots_into_prompt must be false")
        if role.role_id == "grey_worm" and not role.hindsight_guard_note:
            raise ValueError(f"{path}: grey_worm requires non-empty hindsight_guard_note")
        seen_advocates.add(role.role_id)
        validated.append(
            f"PASS AdvocateRole: {path.relative_to(root)} ({role.role_id} {role.version})"
        )
    if seen_advocates != EXPECTED_ADVOCATES:
        raise ValueError(
            f"Expected advocates {sorted(EXPECTED_ADVOCATES)}, found {sorted(seen_advocates)}"
        )

    judge_dir = root / "assets" / "roles" / "judges"
    judge_files = sorted(judge_dir.glob("*.json"))
    seen_judges: set[str] = set()
    for path in judge_files:
        judge = _load_and_validate(path, JudgeRole)
        if judge.role_id == "judge_c_arendt":
            phrases = [p.lower() for p in judge.hard_rules.banned_phrases]
            if "banality of evil" not in phrases:
                raise ValueError(f"{path}: judge_c_arendt must ban 'banality of evil'")
        seen_judges.add(judge.role_id)
        validated.append(
            f"PASS JudgeRole: {path.relative_to(root)} ({judge.role_id} {judge.version})"
        )
    if seen_judges != EXPECTED_JUDGES:
        raise ValueError(f"Expected judges {sorted(EXPECTED_JUDGES)}, found {sorted(seen_judges)}")

    models_path = root / "config" / "models.json"
    models_cfg = _load_and_validate(models_path, ModelsConfig)
    check_model_presets(models_cfg)
    validated.append(
        f"PASS ModelsConfig: {models_path.relative_to(root)} ({len(models_cfg.presets)} presets)"
    )

    return validated


def main() -> int:
    """CLI entrypoint for asset validation."""
    try:
        results = validate_all_assets()
    except Exception as exc:  # noqa: BLE001
        print(f"ASSET VALIDATION FAILED: {exc}", file=sys.stderr)
        return 1

    for line in results:
        print(line)
    print(f"All {len(results)} asset checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
