# Indicator standardisation and scoring

This guide describes the current indicator definitions, eligibility rules, presets, and score calculation. Measurement is implemented in `src/florida_mapper/indicators.py`; standardisation and scoring are in `src/florida_mapper/scoring.py`; settings live in `config/indicators.toml` and `config/presets.toml`.

## Model

The score is a weighted mean of standardised indicator values:

```text
score = sum(weight_i * standardised_value_i) / sum(weight_i for measured indicators)
```

Each indicator is oriented so a higher standardised value represents higher priority. Missing indicators are omitted for that parcel, and the remaining weights are renormalised. Scores range from 0 to 1.

Weights are chosen by the project team; they are not learned from data. The model does not yet have ground-truth labels or a validated accuracy metric.

## Pipeline and viewer

The pipeline fetches sources, prepares parcels, measures indicators, applies eligibility, standardises indicators, scores, and exports a GeoPackage plus browser data. Standardisation is fitted once on the eligible parcels in the current AOI. The viewer can change weights and presets using the exported standardised values, but it does not fetch data, change eligibility, or refit standardisation.

Because standardisation is AOI-relative, the same raw parcel can receive a different standardised value in another AOI. Scores should not be compared across AOIs as statewide rankings. A common Florida-wide reference scale has been discussed but is not implemented.

```bash
uv run python -m florida_mapper.score \
  --parcels data/processed/<region>_parcel_review.gpkg \
  --landcover data/raw/fetched/<region>/statewide_landcover.gpkg \
  --hydrography data/raw/fetched/<region>/fhd_24k_areas.gpkg \
  --protected data/raw/fetched/<region>/fnai_flma.gpkg \
  --protected-layer fnai_flma \
  --output data/processed/<region>_parcel_scored.gpkg \
  --preset low_assessed_value_connectivity
```

Every source argument is optional. Indicators whose source is absent are skipped, and indicators
whose column holds no values are dropped with a message, so a partial run still produces a score
from what could be measured.

### Where weights can change, and where they cannot

Standardisation is fitted once, when the pipeline runs. It depends on the parcels present in the
area of interest and on each indicator's direction -- not on the weights. Weights enter only at
the final aggregation step.

That split is what lets the browser viewer move weights live. The pipeline writes the
standardised values into the output as `std_<indicator>` columns -- for every indicator that
has values, including those at weight 0 in the run, so any preset can be applied later -- the
export carries them, and the viewer recomputes

```
score = Σ(wᵢ · std_i) / Σwᵢ
```

with the weights set on screen. Nothing is refetched and nothing is re-standardised, so the
result is identical to running the pipeline at those weights.

An indicator at weight 0 contributes nothing: it is left out of both sums, its contribution
column is 0, and it does not count toward `indicators_scored`. So the pipeline's scores are
exactly those of `score_parcels` given only the weighted indicators.

Because that is a second implementation of the rules in `scoring.py`, it is tested rather than
assumed: `tests/test_viewer.py` runs the viewer's own JavaScript under Node, at every preset's
weights, against `score_parcels` at the same weights and requires exact agreement -- identical
scores and identical class labels. Node is not installed on the development machine, so on
2026-12-02 the same comparison was run in a browser, after `f4a091c`'s eligibility and preset
changes, against the Upper Myakka export: Default, both named presets and four custom weight
sets each gave 318 scored, a maximum score difference of 0, zero class mismatches and
32 / 64 / 222.

Two consequences worth stating plainly:

- **Class sizes hold as weights change; membership moves.** The breaks are percentiles, so the
  high/medium/low counts stay fixed while which parcels occupy them churns.
- **Weights set in the viewer are a view-level override.** The file on disk is unchanged and
  `config/indicators.toml` still holds the configured defaults.

Changing an area of interest, an indicator's definition or its direction changes the
standardisation itself, so those require a pipeline run.

The viewer’s High/Medium/Low groups use the configured class breaks. Current breaks are `[0.10, 0.30]`: the top 10% of scored parcels are High, the next 20% Medium, and the remaining 70% Low. Counts stay near those proportions when weights change; which parcels belong to each class can change.

## Indicators

| Indicator | Measurement | Direction | Current role |
|---|---|---|---|
| Natural cover | `lc_natural_ratio`: share in FLUCCS level-1 rangeland and upland forest | Higher is better | Weighted in both named presets |
| Wetland | `lc_wetland_ratio`: share in FLUCCS level-1 code 6000 | Higher is better | Separate from natural cover; weighted in both named presets |
| Connectivity | `distance_to_protected_m`: distance to nearby FNAI managed lands | Lower is better | Parcels within 20 km are measured; farther/no-feature cases are unmeasured |
| Parcel size | `parcel_area_acres`, calculated from projected geometry | Higher is better | Weighted in both named presets |
| Land cost | `land_value_per_acre = LND_VAL / parcel_area_acres` | Lower is better | Assessed-land-value proxy; weighted only in Low Assessed Value & Connectivity |
| Surface water | `hydro_surface_water_ratio`, parcel share intersecting FHD 24K Area polygons | Not settled | Measured when data are supplied; weight remains zero |

The FLUCCS level-1 crosswalk used by the code is:

| Code | Group |
|---|---|
| 1000 Urban and built-up | Developed |
| 2000 Agriculture | Working |
| 3000 Rangeland | Natural |
| 4000 Upland forest | Natural |
| 5000 Water | Water |
| 6000 Wetlands | Wetland only |
| 7000 Barren land | Other |
| 8000 Transportation, communication, utilities | Developed |
| 9000 Special classifications | Other |
| Null or unmapped | Unclassified |

Wetland area is not included in natural cover, avoiding a second natural-cover signal for the same mapped area. The surface-water indicator currently uses FHD 24K Area only; it is not a comprehensive surface-water, stream, or water-quality measure and may overlap land-cover wetland classes. Keep its weight at zero until that measurement is reviewed.

### Current weights

The Default weights are in `config/indicators.toml`: natural cover, wetland, connectivity, and size each have weight 1; land cost and surface water have weight 0. Named weights are in `config/presets.toml`:

| Preset | Natural cover | Wetland | Connectivity | Size | Land cost | Surface water |
|---|---:|---:|---:|---:|---:|---:|
| Habitat & Wetland Focus | 2.5 | 2.5 | 0.5 | 0.5 | 0 | 0 |
| Low Assessed Value & Connectivity | 0.5 | 0.5 | 1.5 | 0.5 | 3.0 | 0 |

Weights are relative and normalised during scoring. `LND_VAL` is land-only assessed value, not market sale price or a purchase offer. The pipeline requests the scoring parcel fields by default; a standalone fetch defaults to identifiers only.

## Standardisation

The default method is `percentile`: rank eligible parcels on each indicator, then rescale ranks to 0–1, reversing indicators whose direction is “lower is better.” This keeps ties and outliers from dominating as strongly as min-max scaling can. Alternatives are `minmax` and `robust_minmax`, selectable in `config/indicators.toml` or with the pipeline’s `--method` option.

A constant indicator standardises to 0.5 for all measured eligible parcels. It does not distinguish them, so weighting it consumes share without changing their relative order. The scoring commands warn when this occurs.

## Eligibility

Eligibility is applied before standardisation, so it determines which parcels can be ranked and which values define the AOI percentiles. Current rules in `config/indicators.toml` are:

1. Exclude parcels that are fully covered by the mapped conservation-land union. Partial overlaps are retained with a `protected_overlap_ratio`; their indicators currently use the full parcel geometry, including the already protected portion.
2. Require an eligible statewide `DOR_UC` use code. By default, the candidate codes include vacant residential, agricultural/timber/grazing/grove codes, outdoor recreation, and acreage not zoned agricultural; government, utility, mining, submerged, waste, and centrally assessed codes are excluded.
3. Require at least 5 acres.
4. Require at least 10% combined natural-cover and wetland area.

The funnel is printed for each run. `PA_UC` is county-defined and is not used for statewide eligibility. Repeated parcel IDs are flagged, but overlapping candidate-parcel geometries are not currently detected or removed.

## Missing data and coverage

An indicator missing on one parcel is omitted for that parcel; it is not converted to a zero. The score uses the other available weighted indicators, and the output records `indicators_scored` and `score_weight_coverage`. A parcel with no measurable indicator carrying positive weight is left unscored.

Land-cover shares carry `lc_coverage_ratio`. If the source covers less than the configured `--min-coverage` (default 0.5), natural-cover and wetland values are marked missing rather than interpreted as zero. Parcels without a conservation feature within the 20 km search area have no measured connectivity value, rather than being assigned an arbitrary far distance.

If `LND_VAL` is missing or nonnumeric, land cost is missing for that parcel. A numeric zero is currently treated as a real zero value; data review is needed before assuming such values indicate genuinely low assessed cost.

## Validation status and limitations

The model is a screening prototype. It has not been validated against a statewide ground-truth set, and the current thresholds and weights are starting choices rather than ecological standards.

The next validation work is to hold an AOI and preset constant while comparing candidate thresholds (for example 1, 5, and 10 acres; 5%, 10%, and 20% combined habitat). For each combination, compare the eligible count, overlap of the top candidates, and rank changes among parcels eligible in both runs. High/Medium/Low counts alone are not a stability measure because their proportions are configured by percentile breaks. Repeat in AOIs with different land-cover and parcel patterns, and review selected parcels with conservation expertise.

An independent conservation-priority layer can provide a useful agreement check if it was not used to build the score. Agreement is not proof of correctness: land protection also depends on ownership, access, funding, and willingness to sell. The repository does not yet include an automated threshold-sweep or statewide-comparison command.
