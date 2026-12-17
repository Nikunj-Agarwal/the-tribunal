"""Typed asset loaders and deterministic canonical SHA-256 hashing."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from src.core.schemas import AdvocateRole, ChargeSheet, JudgeRole, ModelsConfig

TModel = TypeVar("TModel", bound=BaseModel)

ADVOCATE_ORDER: tuple[str, ...] = (
    "jon_snow",
    "tyrion_lannister",
    "daenerys_targaryen",
    "grey_worm",
)
JUDGE_ORDER: tuple[str, ...] = (
    "judge_a_kant",
    "judge_b_mill",
    "judge_c_arendt",
)


@dataclass(frozen=True)
class LoadedAsset(Generic[TModel]):
    """Validated JSON asset paired with its source path and canonical SHA-256 hash."""

    data: TModel
    path: Path
    sha256: str


@dataclass(frozen=True)
class AssetBundle:
    """All canonical Tribunal assets loaded and hashed for a run."""

    canonical_case: LoadedAsset[ChargeSheet]
    advocates: dict[str, LoadedAsset[AdvocateRole]]
    judges: dict[str, LoadedAsset[JudgeRole]]
    models_config: LoadedAsset[ModelsConfig]


def get_default_repo_root() -> Path:
    """Return the repository root path."""
    return Path(__file__).resolve().parents[2]


def compute_canonical_sha256(data: BaseModel | Mapping[str, Any]) -> str:
    """Compute a cross-OS deterministic SHA-256 hex digest over canonical UTF-8 JSON."""
    payload: Mapping[str, Any] = (
        data.model_dump(mode="json") if isinstance(data, BaseModel) else dict(data)
    )
    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _load_typed_asset(path: Path, model_cls: type[TModel]) -> LoadedAsset[TModel]:
    if not path.is_file():
        raise FileNotFoundError(f"Required asset file not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    model = model_cls.model_validate(raw)
    return LoadedAsset(data=model, path=path, sha256=compute_canonical_sha256(model))


def load_canonical_case(repo_root: Path | None = None) -> LoadedAsset[ChargeSheet]:
    """Load and hash the canonical TRB-JS-001 Charge Sheet."""
    root = repo_root if repo_root is not None else get_default_repo_root()
    return _load_typed_asset(root / "assets" / "cases" / "trb-js-001.json", ChargeSheet)


def load_advocate_roles(repo_root: Path | None = None) -> dict[str, LoadedAsset[AdvocateRole]]:
    """Load and hash all 4 versioned Advocate profiles in canonical order."""
    root = repo_root if repo_root is not None else get_default_repo_root()
    advocates_dir = root / "assets" / "roles" / "advocates"
    loaded_by_id: dict[str, LoadedAsset[AdvocateRole]] = {}
    for path in sorted(advocates_dir.glob("*.json")):
        asset = _load_typed_asset(path, AdvocateRole)
        loaded_by_id[asset.data.role_id] = asset

    missing = [role_id for role_id in ADVOCATE_ORDER if role_id not in loaded_by_id]
    if missing:
        raise ValueError(f"Missing required advocate role assets: {missing}")
    return {role_id: loaded_by_id[role_id] for role_id in ADVOCATE_ORDER}


def load_judge_roles(repo_root: Path | None = None) -> dict[str, LoadedAsset[JudgeRole]]:
    """Load and hash all 3 versioned Judge profiles in canonical order."""
    root = repo_root if repo_root is not None else get_default_repo_root()
    judges_dir = root / "assets" / "roles" / "judges"
    loaded_by_id: dict[str, LoadedAsset[JudgeRole]] = {}
    for path in sorted(judges_dir.glob("*.json")):
        asset = _load_typed_asset(path, JudgeRole)
        loaded_by_id[asset.data.role_id] = asset

    missing = [role_id for role_id in JUDGE_ORDER if role_id not in loaded_by_id]
    if missing:
        raise ValueError(f"Missing required judge role assets: {missing}")
    return {role_id: loaded_by_id[role_id] for role_id in JUDGE_ORDER}


def load_models_config(repo_root: Path | None = None) -> LoadedAsset[ModelsConfig]:
    """Load and hash config/models.json."""
    root = repo_root if repo_root is not None else get_default_repo_root()
    return _load_typed_asset(root / "config" / "models.json", ModelsConfig)


def load_asset_bundle(repo_root: Path | None = None) -> AssetBundle:
    """Load the complete set of Tribunal cases, roles, and model configuration."""
    root = repo_root if repo_root is not None else get_default_repo_root()
    return AssetBundle(
        canonical_case=load_canonical_case(root),
        advocates=load_advocate_roles(root),
        judges=load_judge_roles(root),
        models_config=load_models_config(root),
    )
