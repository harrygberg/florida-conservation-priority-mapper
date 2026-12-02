"""Weighted linear combination of standardised parcel indicators.

The model is deliberately simple: every indicator is rescaled to a common 0-1 range, flipped
where a lower raw value means higher conservation priority, and combined as a weighted mean.
Nothing is fitted to data, so there are no learned parameters and no accuracy measure; the
weights are inputs supplied by the user. See ``docs/SCORING.md`` for what that implies for
validation.

Two choices carry more of the result than the weights do, so both are explicit here:

*Standardisation method.* Min-max anchors the scale to the single most extreme parcel. Florida
parcels are frequently whole PLSS sections of about 640 acres, so an acreage column is often a
tight spike with a few large outliers; min-max then crushes most parcels against zero and the
indicator stops discriminating. ``percentile`` is the default for that reason. ``robust_minmax``
clips to the 5th/95th percentile first and is a middle option when the raw spacing matters.

*Missing data.* An indicator that is NaN for a parcel is dropped for that parcel only, and the
remaining weights are renormalised, rather than being treated as a zero score. Every scored row
reports how much of the total weight was actually available, so a parcel scored on half its
indicators is visible instead of silently comparable to a fully measured one.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd

from .paths import project_path

StandardisationMethod = Literal["percentile", "minmax", "robust_minmax"]
Direction = Literal["higher", "lower"]

SCORE_COLUMN = "priority_score"
CLASS_COLUMN = "priority_class"
COVERAGE_COLUMN = "score_weight_coverage"
COUNT_COLUMN = "indicators_scored"

DEFAULT_CLASS_BREAKS = (0.2, 0.5)


@dataclass(frozen=True)
class IndicatorSpec:
    """One input to the composite score.

    Attributes
    ----------
    name:
        Short identifier used for the generated ``std_``/``contrib_`` column names.
    column:
        Column in the parcel frame holding the raw measurement.
    direction:
        ``"higher"`` when a larger raw value means higher priority, ``"lower"`` when it does not
        (distance to conserved land, cost per acre).
    weight:
        Relative weight. Weights are renormalised by their sum, so only ratios matter.
    description:
        Plain-language meaning, carried through to the scoring report.
    """

    name: str
    column: str
    direction: Direction = "higher"
    weight: float = 1.0
    description: str = ""

    def __post_init__(self) -> None:
        if self.direction not in ("higher", "lower"):
            raise ValueError(f"{self.name}: direction must be 'higher' or 'lower'.")
        if self.weight < 0:
            raise ValueError(f"{self.name}: weight must not be negative.")


def standardise(
    values: pd.Series,
    *,
    method: StandardisationMethod = "percentile",
    direction: Direction = "higher",
) -> pd.Series:
    """Rescale one indicator to 0-1, preserving NaN and honouring its direction."""
    numeric = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan)
    present = numeric.notna()
    scaled = pd.Series(np.nan, index=numeric.index, dtype="float64")

    if not present.any():
        return scaled

    if method == "percentile":
        ranks = numeric.rank(method="average")
        count = int(present.sum())
        scaled = pd.Series(0.5, index=numeric.index, dtype="float64").where(present, np.nan)
        if count > 1:
            scaled = (ranks - 1.0) / (count - 1.0)
    elif method in ("minmax", "robust_minmax"):
        working = numeric
        if method == "robust_minmax":
            low, high = numeric.quantile([0.05, 0.95])
            if np.isfinite(low) and np.isfinite(high) and high > low:
                working = numeric.clip(low, high)
        low = working.min()
        high = working.max()
        if not np.isfinite(low) or not np.isfinite(high) or high <= low:
            scaled = pd.Series(0.5, index=numeric.index, dtype="float64").where(present, np.nan)
        else:
            scaled = (working - low) / (high - low)
    else:
        raise ValueError(f"Unknown standardisation method: {method!r}")

    if direction == "lower":
        scaled = 1.0 - scaled
    return scaled.clip(0.0, 1.0)


def score_parcels(
    parcels: pd.DataFrame,
    specs: Sequence[IndicatorSpec],
    *,
    method: StandardisationMethod = "percentile",
    class_breaks: tuple[float, float] = DEFAULT_CLASS_BREAKS,
    eligible_column: str | None = "eligible_for_review",
) -> pd.DataFrame:
    """Compute the composite priority score and per-indicator contributions.

    Standardisation is fitted on eligible parcels only, so ineligible rows cannot stretch the
    scale. Ineligible rows are carried through unscored. It does not depend on the weights, so
    an indicator passed at weight 0 is standardised but changes nothing else: its contribution
    is 0 and it counts toward neither the denominator nor ``indicators_scored``.

    Returns a copy with ``std_<name>`` and ``contrib_<name>`` columns per indicator, plus
    ``priority_score``, ``priority_class``, ``indicators_scored`` and ``score_weight_coverage``.
    Contributions sum to the score, so they can be reported directly as "why this parcel".
    """
    if not specs:
        raise ValueError("At least one indicator specification is required.")
    missing = [spec.column for spec in specs if spec.column not in parcels.columns]
    if missing:
        raise ValueError(f"Indicator columns were not found in the parcel frame: {missing}")
    total_weight = sum(spec.weight for spec in specs)
    if total_weight <= 0:
        raise ValueError("At least one indicator must carry a positive weight.")
    low_break, high_break = class_breaks
    if not 0 < low_break < high_break < 1:
        raise ValueError("class_breaks must satisfy 0 < low < high < 1.")

    result = parcels.copy()
    if eligible_column and eligible_column in result.columns:
        eligible = result[eligible_column].fillna(False).astype(bool)
    else:
        eligible = pd.Series(True, index=result.index)

    standardised: dict[str, pd.Series] = {}
    for spec in specs:
        fitted = standardise(
            result.loc[eligible, spec.column], method=method, direction=spec.direction
        )
        column = pd.Series(np.nan, index=result.index, dtype="float64")
        column.loc[eligible] = fitted
        standardised[spec.name] = column
        result[f"std_{spec.name}"] = column

    matrix = pd.DataFrame(standardised, index=result.index)
    weights = pd.Series({spec.name: float(spec.weight) for spec in specs}, dtype="float64")

    available = matrix.notna()
    # Weight actually usable for each row: indicators that are missing there drop out.
    row_weights = available.mul(weights, axis=1)
    denominator = row_weights.sum(axis=1)
    scorable = eligible & (denominator > 0)

    weighted = matrix.fillna(0.0).mul(row_weights)
    score = weighted.sum(axis=1).div(denominator.where(denominator > 0))

    result[SCORE_COLUMN] = score.where(scorable)
    for spec in specs:
        contribution = weighted[spec.name].div(denominator.where(denominator > 0))
        result[f"contrib_{spec.name}"] = contribution.where(scorable)
    # Only indicators that carry weight count as scored: one at weight 0 is standardised so a
    # viewer can re-weight it, but it did not contribute to this score.
    counted = available.loc[:, weights > 0]
    result[COUNT_COLUMN] = counted.sum(axis=1).where(scorable).astype("Int64")
    result[COVERAGE_COLUMN] = (denominator / total_weight).where(scorable)

    result[CLASS_COLUMN] = _classify(result[SCORE_COLUMN], low_break, high_break)
    return result


def _classify(score: pd.Series, low_break: float, high_break: float) -> pd.Series:
    """Label scored parcels high/medium/low by position within the scored set."""
    # A typed string column, not object: an object column holding pd.NA is written to a
    # GeoPackage as the text '<NA>', so unscored parcels would not read back as NULL.
    labels = pd.Series(pd.NA, index=score.index, dtype="string")
    present = score.notna()
    if not present.any():
        return labels
    # Rank descending so the highest score sits at position 0.
    position = score.rank(ascending=False, method="first") - 1.0
    count = int(present.sum())
    share = position / count
    labels.loc[present & (share < low_break)] = "high"
    labels.loc[present & (share >= low_break) & (share < high_break)] = "medium"
    labels.loc[present & (share >= high_break)] = "low"
    return labels


def load_indicator_config(
    path: str | Path,
    *,
    preset: str | None = None,
    presets_path: str | Path | None = None,
) -> tuple[list[IndicatorSpec], dict[str, object], dict[str, object]]:
    """Read indicator specifications, scoring options and eligibility rules from a TOML file.

    Returns ``(specs, scoring_options, eligibility_rules)``. Eligibility is returned alongside
    the indicators because it is part of the same judgement: which parcels can be ranked at
    all, and how they are compared once they are.
    """
    with open(path, "rb") as handle:
        document = tomllib.load(handle)

    entries = document.get("indicator")
    if not entries:
        raise ValueError(f"{Path(path).name} defines no [[indicator]] entries.")

    specs: list[IndicatorSpec] = []
    seen: set[str] = set()
    for entry in entries:
        for key in ("name", "column"):
            if key not in entry:
                raise ValueError(f"{Path(path).name}: every indicator needs a {key!r}.")
        name = str(entry["name"])
        if name in seen:
            raise ValueError(f"{Path(path).name}: duplicate indicator name {name!r}.")
        seen.add(name)
        specs.append(
            IndicatorSpec(
                name=name,
                column=str(entry["column"]),
                direction=entry.get("direction", "higher"),
                weight=float(entry.get("weight", 1.0)),
                description=str(entry.get("description", "")),
            )
        )

    if preset is not None:
        preset_file = Path(presets_path) if presets_path is not None else project_path(
            "config", "presets.toml"
        )
        with open(preset_file, "rb") as handle:
            preset_document = tomllib.load(handle)
        presets = preset_document.get("presets", {})
        if preset not in presets:
            available = ", ".join(sorted(presets)) or "none"
            raise ValueError(f"Unknown weight preset {preset!r}; available presets: {available}.")
        weights = presets[preset].get("weights", {})
        expected = {spec.name for spec in specs}
        supplied = set(weights)
        if supplied != expected:
            missing = sorted(expected - supplied)
            extra = sorted(supplied - expected)
            raise ValueError(
                f"Preset {preset!r} must define every indicator weight; "
                f"missing={missing}, unknown={extra}."
            )
        updated_specs: list[IndicatorSpec] = []
        for spec in specs:
            try:
                weight = float(weights[spec.name])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Preset {preset!r} has an invalid weight for {spec.name!r}."
                ) from exc
            if not np.isfinite(weight) or weight < 0:
                raise ValueError(
                    f"Preset {preset!r} weight for {spec.name!r} must be finite and non-negative."
                )
            updated_specs.append(replace(spec, weight=weight))
        specs = updated_specs

    options = dict(document.get("scoring", {}))
    eligibility = dict(document.get("eligibility", {}))
    return specs, options, eligibility


def available_specs(
    specs: Iterable[IndicatorSpec], parcels: pd.DataFrame
) -> tuple[list[IndicatorSpec], list[IndicatorSpec]]:
    """Split configured indicators into those the frame can supply and those it cannot."""
    usable: list[IndicatorSpec] = []
    unusable: list[IndicatorSpec] = []
    for spec in specs:
        column = parcels.get(spec.column)
        if column is None or pd.to_numeric(column, errors="coerce").notna().sum() == 0:
            unusable.append(spec)
        else:
            usable.append(spec)
    return usable, unusable


def scoring_specs(
    specs: Iterable[IndicatorSpec], parcels: pd.DataFrame
) -> tuple[list[IndicatorSpec], list[IndicatorSpec]]:
    """Choose the indicators a run standardises: every measurable one, whatever its weight.

    Returns ``(standardised, unmeasurable)``. Weight-0 indicators are kept so that the export
    carries their standardised values and a viewer can switch presets without a pipeline run;
    :func:`score_parcels` gives them no influence on the score. Raises when no measurable
    indicator has a positive weight, since there is then nothing to score.
    """
    usable, unusable = available_specs(specs, parcels)
    if not usable:
        raise ValueError("No configured indicator could be measured for these parcels.")
    if not any(spec.weight > 0 for spec in usable):
        unweighted = ", ".join(spec.name for spec in usable)
        raise ValueError(
            "Every indicator that could be measured has weight 0 in this configuration "
            f"({unweighted}); give at least one a positive weight."
        )
    return usable, unusable


def load_weight_presets(
    config_path: str | Path, presets_path: str | Path | None = None
) -> list[dict[str, object]]:
    """Every weight set a viewer can offer: the config's own weights, then each named preset.

    Each entry is ``{"name", "label", "description", "weights"}``. The defaults have
    ``name=None``, matching an unset ``--preset``. Weights are read through
    :func:`load_indicator_config`, so a preset is validated exactly as a run would validate
    it. A missing presets file means the defaults alone.
    """
    specs, _, _ = load_indicator_config(config_path)
    entries: list[dict[str, object]] = [
        {
            "name": None,
            "label": "Default",
            "description": f"The weights in {Path(config_path).name}.",
            "weights": {spec.name: float(spec.weight) for spec in specs},
        }
    ]
    preset_file = Path(presets_path) if presets_path is not None else project_path(
        "config", "presets.toml"
    )
    if not preset_file.is_file():
        return entries
    with open(preset_file, "rb") as handle:
        presets = tomllib.load(handle).get("presets", {})
    for name, body in presets.items():
        preset_specs, _, _ = load_indicator_config(
            config_path, preset=name, presets_path=preset_file
        )
        entries.append(
            {
                "name": name,
                "label": str(body.get("label", name)),
                "description": str(body.get("description", "")),
                "weights": {spec.name: float(spec.weight) for spec in preset_specs},
            }
        )
    return entries
