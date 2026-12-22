"""Strict Pydantic v2 schemas for The Tribunal assets and agent outputs."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


class StrictBaseModel(BaseModel):
    """Base model forbidding unexpected extra fields."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class UserTextModel(StrictBaseModel):
    """Base for user-supplied text. Rejects NUL, which PostgreSQL cannot store."""

    @field_validator("*")
    @classmethod
    def reject_nul_characters(cls, value: Any) -> Any:
        items = value if isinstance(value, list) else [value]
        if any(isinstance(item, str) and "\x00" in item for item in items):
            raise ValueError("text must not contain NUL (U+0000) characters")
        return value


class AgreedFact(UserTextModel):
    """Single indexed agreed fact in a Charge Sheet (F1..Fn)."""

    id: str = Field(min_length=2, max_length=8, pattern=r"^F\d+$")
    text: str = Field(min_length=1, max_length=1000)


class OpenQuestion(UserTextModel):
    """Open question framed for Tribunal deliberation."""

    topic: str = Field(min_length=1, max_length=200)
    question: str = Field(min_length=1, max_length=1000)


# Verdict labels are interpolated into the judges' system prompt, so they are restricted
# to one short line that cannot carry quotes, braces, markup, or newlines.
VerdictLabel = Annotated[
    str,
    StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9 _\-/]+$"),
]
RuleText = Annotated[str, StringConstraints(max_length=1000)]


class ChargeSheet(UserTextModel):
    """Size-bounded input contract for a Tribunal Charge Sheet (SPEC.md Section 2)."""

    case_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    source_scope: str = Field(min_length=1, max_length=500)
    defendant: str = Field(min_length=1, max_length=200)
    deceased_or_subject: str = Field(min_length=1, max_length=200)
    act: str = Field(min_length=1, max_length=500)
    question: str = Field(min_length=1, max_length=1000)
    allowed_verdicts: list[VerdictLabel] = Field(
        default_factory=lambda: ["JUSTIFIED", "NOT JUSTIFIED"],
        min_length=2,
        max_length=10,
    )
    type_of_judgment: str | None = Field(default=None, max_length=1000)
    agreed_facts: list[AgreedFact] = Field(min_length=2, max_length=25)
    open_questions: list[OpenQuestion] = Field(default_factory=list, max_length=25)
    note_to_judges: str | None = Field(default=None, max_length=2000)
    evidence_rules: list[RuleText] = Field(default_factory=list, max_length=25)
    disallowed_sources: list[RuleText] = Field(default_factory=list, max_length=25)

    @field_validator("allowed_verdicts")
    @classmethod
    def validate_allowed_verdicts(cls, verdicts: list[str]) -> list[str]:
        if len(set(verdicts)) != len(verdicts):
            raise ValueError("allowed_verdicts must contain distinct verdict labels")
        return verdicts

    @field_validator("agreed_facts")
    @classmethod
    def validate_unique_fact_ids(cls, facts: list[AgreedFact]) -> list[AgreedFact]:
        fact_ids = [fact.id for fact in facts]
        if len(fact_ids) != len(set(fact_ids)):
            raise ValueError("agreed_facts IDs must be unique")
        return facts


class AdvocateRole(StrictBaseModel):
    """Versioned Advocate profile stored under assets/roles/advocates/."""

    role_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    side: Literal["defense", "prosecution"]
    subtitle: str = Field(min_length=1)
    task: str = Field(min_length=1)
    background: str = Field(min_length=1)
    values: list[str] = Field(min_length=1)
    key_evidence: list[str] = Field(min_length=1)
    how_to_argue: str = Field(min_length=1)
    must_admit: list[str] = Field(min_length=1)
    blind_spots: list[str] = Field(min_length=1)
    inject_blind_spots_into_prompt: bool = False
    hindsight_guard_note: str | None = None
    tone: str = Field(min_length=1)
    must_not: list[str] = Field(min_length=1)


class BookFramework(StrictBaseModel):
    """Book takeaway anchoring a Judge profile."""

    book: str = Field(min_length=1)
    takeaway: str = Field(min_length=1)


class JudgeHardRules(StrictBaseModel):
    """Machine-checkable Gate A hard constraints for a Judge role."""

    banned_phrases: list[str] = Field(default_factory=list)
    reject_thinker_impersonation: bool = True
    forbid_fabricated_numbers: bool = False


class JudgeRole(StrictBaseModel):
    """Versioned Judge profile stored under assets/roles/judges/."""

    role_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    framework_thinker: str = Field(min_length=1)
    main_focus: str = Field(min_length=1)
    books: list[BookFramework] = Field(min_length=1)
    mandatory_questions: list[str] = Field(min_length=1)
    what_matters_most: str = Field(min_length=1)
    limits: str = Field(min_length=1)
    ruling_instructions: str = Field(min_length=1)
    hard_rules: JudgeHardRules


ProviderName = Literal["openrouter", "nvidia"]
ReasoningEffort = Literal["low", "medium", "high"]


class ModelSelection(StrictBaseModel):
    """Primary and fallback model pair, each with its provider and reasoning options.

    Reasoning options belong to one model. ``reasoning_effort``, ``reasoning_budget``, and
    ``chat_template_kwargs`` describe the primary; only ``fallback_*`` fields describe an
    NVIDIA fallback. An OpenRouter pair may share ``reasoning_effort``, because OpenRouter
    translates it for each model.
    """

    primary: str = Field(min_length=1)
    fallback: str = Field(min_length=1)
    provider: ProviderName = "openrouter"
    fallback_provider: ProviderName | None = None  # None means the same as ``provider``.
    reasoning_effort: ReasoningEffort | None = None
    reasoning_budget: int | None = Field(default=None, ge=1)
    chat_template_kwargs: dict[str, bool | int | str] | None = None
    fallback_reasoning_effort: ReasoningEffort | None = None
    fallback_reasoning_budget: int | None = Field(default=None, ge=1)
    # Overrides the client's stage timeout. It must stay well below the 180s after which
    # startup recovery treats a run with no updates as interrupted.
    timeout_s: float | None = Field(default=None, gt=0, le=120)

    @property
    def resolved_fallback_provider(self) -> ProviderName:
        """Return the provider that serves ``fallback``."""
        return self.provider if self.fallback_provider is None else self.fallback_provider

    @model_validator(mode="after")
    def validate_reasoning_options(self) -> ModelSelection:
        """Refuse options that would be dropped or rejected by the model they are set for."""
        if self.provider == "openrouter" and (
            self.reasoning_budget is not None or self.chat_template_kwargs is not None
        ):
            raise ValueError(
                "reasoning_budget and chat_template_kwargs need provider 'nvidia'"
            )
        if (
            self.resolved_fallback_provider == "openrouter"
            and self.fallback_reasoning_budget is not None
        ):
            raise ValueError("fallback_reasoning_budget needs an 'nvidia' fallback")
        primary_options = (
            self.reasoning_effort,
            self.reasoning_budget,
            self.chat_template_kwargs,
        )
        if sum(option is not None for option in primary_options) > 1:
            raise ValueError("set at most one reasoning option for the primary model")
        if (
            self.fallback_reasoning_effort is not None
            and self.fallback_reasoning_budget is not None
        ):
            raise ValueError("set at most one reasoning option for the fallback model")
        return self


class ModelPreset(StrictBaseModel):
    """Named model routing preset across stages with optional role overrides."""

    label: str = Field(min_length=1)
    description: str = Field(min_length=1)
    advocate: ModelSelection
    judge: ModelSelection
    gate_b_auditor: ModelSelection
    role_overrides: dict[str, ModelSelection] = Field(default_factory=dict)


class BudgetConfig(StrictBaseModel):
    """Server-side spending caps and warning threshold."""

    max_run_cost_usd: float = Field(gt=0)
    daily_system_cap_usd: float = Field(gt=0)
    lifetime_system_cap_usd: float = Field(gt=0)
    alert_pct: int = Field(ge=1, le=100)


class ModelsConfig(StrictBaseModel):
    """Top-level model preset and budget configuration (config/models.json)."""

    presets: dict[str, ModelPreset] = Field(min_length=1)
    budget: BudgetConfig


class GroundedPoint(StrictBaseModel):
    """Fact-grounded claim with explicit prediction/guess labeling."""

    claim: str = Field(min_length=1)
    fact_ids: list[str] = Field(min_length=1)
    contains_prediction: bool
    guess_label: str | None = None

    @model_validator(mode="after")
    def validate_prediction_label(self) -> GroundedPoint:
        if self.contains_prediction and (self.guess_label is None or not self.guess_label):
            raise ValueError("guess_label is required whenever contains_prediction is true")
        return self


class AdvocateBrief(StrictBaseModel):
    """Structured output contract for an Advocate call (SPEC.md Section 4)."""

    position: str = Field(min_length=1)
    arguments: list[GroundedPoint] = Field(min_length=3, max_length=3)
    strongest_point_against: str = Field(min_length=1)
    rebuttal_to_strongest_point: str = Field(min_length=1)
    doubt: str = Field(min_length=1)
    closing: str = Field(min_length=1)


class QuestionAnalysis(StrictBaseModel):
    """Judge deliberation entry for a single mandatory question."""

    question: str = Field(min_length=1)
    analysis: str = Field(min_length=1)


class JudgeRuling(StrictBaseModel):
    """Structured output contract for a Judge call (question_analysis precedes verdict)."""

    question_analysis: list[QuestionAnalysis] = Field(min_length=1)
    verdict: str = Field(min_length=1)
    main_principle: str = Field(min_length=1)
    reasons: list[GroundedPoint] = Field(min_length=2)
    strongest_objection: str = Field(min_length=1)
    response_to_objection: str = Field(min_length=1)
    doubt: str = Field(min_length=1)
