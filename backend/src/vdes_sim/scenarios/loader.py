"""YAML/JSON preset scenario discovery, loading, and validation utilities."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from vdes_sim.scenarios.schema import (
    ScenarioConfig,
    ScenarioSummary,
    ScenarioValidationResult,
)


def get_scenarios_dir() -> Path:
    """Resolve the repository's top-level `scenarios/` directory."""
    # backend/src/vdes_sim/scenarios/loader.py -> parents[4] is repo root
    candidate = Path(__file__).resolve().parents[4] / "scenarios"
    if candidate.is_dir():
        return candidate
    cwd_candidate = Path.cwd() / "scenarios"
    if cwd_candidate.is_dir():
        return cwd_candidate
    return candidate


def list_preset_scenarios(scenarios_dir: Path | None = None) -> list[ScenarioSummary]:
    """Discover and summarize all built-in YAML scenario presets."""
    root = scenarios_dir if scenarios_dir is not None else get_scenarios_dir()
    if not root.is_dir():
        return []
    summaries: list[ScenarioSummary] = []
    for path in sorted(root.glob("*.yaml")):
        cfg = load_scenario_file(path)
        summaries.append(
            ScenarioSummary(
                id=cfg.id,
                name=cfg.name,
                description=cfg.description,
                mode=cfg.mode,
                num_vessels=cfg.topology.num_vessels,
                duration_frames=cfg.duration_frames,
                active_subsystems=cfg.active_subsystems(),
            )
        )
    return summaries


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
    if direct.is_file():
        return load_scenario_file(direct)
    for path in sorted(root.glob("*.yaml")):
        cfg = load_scenario_file(path)
        if cfg.id == scenario_id:
            return cfg
    raise FileNotFoundError(f"Preset scenario '{scenario_id}' not found in {root}")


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
