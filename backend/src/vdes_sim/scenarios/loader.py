"""YAML/JSON preset & custom scenario discovery, persistence, loading, and validation utilities."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError

from vdes_sim.core.paths import (
    get_builtin_scenarios_dir,
    get_custom_scenarios_writable_dir,
    is_frozen,
)
from vdes_sim.scenarios.schema import (
    ScenarioConfig,
    ScenarioSummary,
    ScenarioValidationResult,
    validate_custom_scenario_id,
)


class BuiltinScenarioProtectedError(PermissionError):
    """Raised when attempting to create, overwrite, or delete a read-only built-in preset."""


class ScenarioAlreadyExistsError(FileExistsError):
    """Raised when creating a custom scenario whose ID already exists without overwrite=True."""


def get_scenarios_dir() -> Path:
    """Resolve the read-only built-in `scenarios/` directory (dev or frozen bundle)."""
    return get_builtin_scenarios_dir()


def get_custom_scenarios_dir(scenarios_dir: Path | None = None) -> Path:
    """Resolve the writable persistence directory for user-defined scenarios.

    - Explicit `scenarios_dir` argument preserves isolated test overrides (`scenarios_dir/custom`).
    - Frozen mode or explicit `VDES_DATA_DIR` persists under the OS user data directory.
    - Standard dev mode persists in the repository `scenarios/custom/` directory.
    """
    if scenarios_dir is not None:
        return scenarios_dir / "custom"
    if is_frozen() or os.environ.get("VDES_DATA_DIR"):
        return get_custom_scenarios_writable_dir()
    return get_scenarios_dir() / "custom"


def _build_summary(
    cfg: ScenarioConfig,
    *,
    source: Literal["builtin", "custom"],
    path: Path,
) -> ScenarioSummary:
    updated_at = path.stat().st_mtime if path.is_file() else None
    return ScenarioSummary(
        id=cfg.id,
        name=cfg.name,
        description=cfg.description,
        mode=cfg.mode,
        num_vessels=cfg.topology.num_vessels,
        duration_frames=cfg.duration_frames,
        active_subsystems=cfg.active_subsystems(),
        source=source,
        updated_at=updated_at,
    )


def _builtin_scenario_ids(scenarios_dir: Path | None = None) -> set[str]:
    root = scenarios_dir if scenarios_dir is not None else get_scenarios_dir()
    if not root.is_dir():
        return set()
    ids: set[str] = set()
    for path in root.glob("*.yaml"):
        ids.add(path.stem)
        try:
            cfg = load_scenario_file(path)
            ids.add(cfg.id)
        except Exception:
            continue
    return ids


def is_builtin_scenario(scenario_id: str, scenarios_dir: Path | None = None) -> bool:
    """Return True if scenario_id matches any built-in read-only preset."""
    return scenario_id in _builtin_scenario_ids(scenarios_dir)


def list_preset_scenarios(scenarios_dir: Path | None = None) -> list[ScenarioSummary]:
    """Discover and summarize all built-in YAML scenario presets."""
    root = scenarios_dir if scenarios_dir is not None else get_scenarios_dir()
    if not root.is_dir():
        return []
    summaries: list[ScenarioSummary] = []
    for path in sorted(root.glob("*.yaml")):
        cfg = load_scenario_file(path)
        summaries.append(_build_summary(cfg, source="builtin", path=path))
    return summaries


def list_custom_scenarios(scenarios_dir: Path | None = None) -> list[ScenarioSummary]:
    """Discover and summarize all user-saved custom scenarios (newest updated first)."""
    custom_dir = get_custom_scenarios_dir(scenarios_dir)
    if not custom_dir.is_dir():
        return []
    summaries: list[ScenarioSummary] = []
    for path in sorted(custom_dir.glob("*.yaml")):
        try:
            cfg = load_scenario_file(path)
        except Exception:
            continue
        summaries.append(_build_summary(cfg, source="custom", path=path))
    summaries.sort(key=lambda s: s.updated_at or 0.0, reverse=True)
    return summaries


def list_all_scenarios(scenarios_dir: Path | None = None) -> list[ScenarioSummary]:
    """Return built-in presets followed by user-defined custom scenarios."""
    return list_preset_scenarios(scenarios_dir) + list_custom_scenarios(scenarios_dir)


def load_scenario_file(path: Path) -> ScenarioConfig:
    """Load and validate a ScenarioConfig from a YAML or JSON file path."""
    raw = path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Scenario file {path} must contain a mapping object")
    return ScenarioConfig.model_validate(data)


def load_preset_scenario(scenario_id: str, scenarios_dir: Path | None = None) -> ScenarioConfig:
    """Load a built-in preset scenario by its ID (or stem filename)."""
    root = scenarios_dir if scenarios_dir is not None else get_scenarios_dir()
    direct = root / f"{scenario_id}.yaml"
    if direct.is_file() and direct.resolve().parent == root.resolve():
        return load_scenario_file(direct)
    for path in sorted(root.glob("*.yaml")):
        cfg = load_scenario_file(path)
        if cfg.id == scenario_id:
            return cfg
    raise FileNotFoundError(f"Preset scenario '{scenario_id}' not found in {root}")


def load_scenario_by_id(scenario_id: str, scenarios_dir: Path | None = None) -> ScenarioConfig:
    """Load either a built-in preset or a saved custom scenario by ID."""
    try:
        return load_preset_scenario(scenario_id, scenarios_dir=scenarios_dir)
    except FileNotFoundError:
        pass

    validate_custom_scenario_id(scenario_id)
    custom_dir = get_custom_scenarios_dir(scenarios_dir)
    target = (custom_dir / f"{scenario_id}.yaml").resolve()
    if custom_dir.is_dir() and target.parent == custom_dir.resolve() and target.is_file():
        return load_scenario_file(target)
    raise FileNotFoundError(f"Scenario '{scenario_id}' not found")


def _resolve_custom_path(scenario_id: str, scenarios_dir: Path | None = None) -> Path:
    validate_custom_scenario_id(scenario_id)
    custom_dir = get_custom_scenarios_dir(scenarios_dir)
    custom_dir.mkdir(parents=True, exist_ok=True)
    target = (custom_dir / f"{scenario_id}.yaml").resolve()
    if target.parent != custom_dir.resolve():
        raise ValueError(f"Unsafe scenario path rejected for id '{scenario_id}'")
    return target


def save_custom_scenario(
    config: ScenarioConfig,
    *,
    overwrite: bool = False,
    scenarios_dir: Path | None = None,
) -> ScenarioSummary:
    """Persist a validated user custom scenario to `scenarios/custom/<id>.yaml`."""
    validate_custom_scenario_id(config.id)
    if is_builtin_scenario(config.id, scenarios_dir=scenarios_dir):
        raise BuiltinScenarioProtectedError(
            f"Built-in preset scenario '{config.id}' is read-only and cannot be overwritten"
        )
    target = _resolve_custom_path(config.id, scenarios_dir=scenarios_dir)
    if target.exists() and not overwrite:
        raise ScenarioAlreadyExistsError(
            f"Custom scenario '{config.id}' already exists; pass overwrite=True or use PUT to update"
        )
    target.write_text(scenario_to_yaml(config), encoding="utf-8")
    return _build_summary(config, source="custom", path=target)


def update_custom_scenario(
    scenario_id: str,
    config: ScenarioConfig,
    *,
    scenarios_dir: Path | None = None,
) -> ScenarioSummary:
    """Update an existing persisted custom scenario (rejects built-in presets & missing IDs)."""
    validate_custom_scenario_id(scenario_id)
    if is_builtin_scenario(scenario_id, scenarios_dir=scenarios_dir):
        raise BuiltinScenarioProtectedError(
            f"Built-in preset scenario '{scenario_id}' is read-only and cannot be modified"
        )
    target = _resolve_custom_path(scenario_id, scenarios_dir=scenarios_dir)
    if not target.is_file():
        raise FileNotFoundError(f"Custom scenario '{scenario_id}' not found")
    normalized = config.model_copy(update={"id": scenario_id})
    target.write_text(scenario_to_yaml(normalized), encoding="utf-8")
    return _build_summary(normalized, source="custom", path=target)


def delete_custom_scenario(scenario_id: str, *, scenarios_dir: Path | None = None) -> None:
    """Delete a persisted custom scenario (rejects built-in presets & missing IDs)."""
    validate_custom_scenario_id(scenario_id)
    if is_builtin_scenario(scenario_id, scenarios_dir=scenarios_dir):
        raise BuiltinScenarioProtectedError(
            f"Built-in preset scenario '{scenario_id}' is read-only and cannot be deleted"
        )
    target = _resolve_custom_path(scenario_id, scenarios_dir=scenarios_dir)
    if not target.is_file():
        raise FileNotFoundError(f"Custom scenario '{scenario_id}' not found")
    target.unlink()


def parse_and_validate_scenario(
    source: str | dict[str, Any],
) -> ScenarioValidationResult:
    """Parse YAML/JSON text or dict and validate against ScenarioConfig."""
    data: Any
    if isinstance(source, str):
        stripped = source.strip()
        if not stripped:
            return ScenarioValidationResult(valid=False, errors=["Empty scenario input"])
        try:
            if stripped.startswith("{"):
                data = json.loads(stripped)
            else:
                data = yaml.safe_load(stripped)
        except (yaml.YAMLError, json.JSONDecodeError) as exc:
            return ScenarioValidationResult(valid=False, errors=[f"Parse error: {exc}"])
    else:
        data = source

    if not isinstance(data, dict):
        return ScenarioValidationResult(
            valid=False, errors=["Scenario payload must deserialize to a mapping/object"]
        )

    try:
        cfg = ScenarioConfig.model_validate(data)
    except ValidationError as exc:
        errors = [
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        ]
        return ScenarioValidationResult(valid=False, errors=errors)

    return ScenarioValidationResult(valid=True, errors=[], normalized=cfg)


def scenario_to_yaml(config: ScenarioConfig) -> str:
    """Serialize a ScenarioConfig cleanly to YAML text."""
    return yaml.safe_dump(
        config.model_dump(mode="json"),
        sort_keys=False,
        allow_unicode=True,
    )
