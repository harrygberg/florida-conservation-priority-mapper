# Indicator standardisation and scoring

This document covers step 5 of the project overview: indicator direction, standardisation, and
configurable weights. The implementation is in `src/florida_mapper/indicators.py` (measurement)
and `src/florida_mapper/scoring.py` (standardisation and combination), configured by
`config/indicators.toml` and named weights in `config/presets.toml`.

## The model

A weighted linear combination of standardised indicators:

```
score = Σ(wᵢ · sᵢ) / Σwᵢ
```

where `sᵢ` is indicator `i` rescaled to 0–1 and `wᵢ` is its weight. Dividing by the total weight
keeps the score in 0–1 whatever the weights are, so runs with different weightings stay
comparable. This is the standard multi-criteria form used in GIS suitability analysis.

Nothing is fitted to data. The weights are inputs, not learned parameters, so the model has no
training set, no accuracy figure and no train/test split. Validation is covered below.

## Pipeline position

```
fetch  →  prepare_parcels  →  indicators  →  scoring
          (repair, project,   (measure per   (standardise,
           conservation       parcel)         weight, rank)
           overlap)
```

Run it as:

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
2026-12-02 the same comparison was run in a browser against the refreshed Hillsborough River
export: both presets and four custom weight sets each gave 1,074 scored, a maximum score
difference of 0, zero class mismatches and 215 / 322 / 537.

Two consequences worth stating plainly:

- **Class sizes hold as weights change; membership moves.** The breaks are percentiles, so the
  high/medium/low counts stay fixed while which parcels occupy them churns.
- **Weights set in the viewer are a view-level override.** The file on disk is unchanged and
  `config/indicators.toml` still holds the configured defaults.

Changing an area of interest, an indicator's definition or its direction changes the
standardisation itself, so those require a pipeline run.

## Indicators

| Indicator | Column | Direction | Source |
|---|---|---|---|
| Natural cover | `lc_natural_ratio` | higher | FLUCCS level 1: rangeland and upland forest |
| Wetland | `lc_wetland_ratio` | higher | FLUCCS level 1 code 6000 |
| Connectivity | `distance_to_protected_m` | **lower** | Distance to nearest FNAI managed area |
| Size | `parcel_area_acres` | higher | Projected parcel area |
| Land cost | `land_value_per_acre` | **lower** | `LND_VAL ÷ acres` (needs the scoring field set) |
| Surface water | `hydro_surface_water_ratio` | undecided | FHD 24K areas |

"Direction" states whether a larger raw value means higher conservation priority. Distance and
cost count downward and are inverted during standardisation.

Two indicators ship at weight zero. `land_cost` needs `LND_VAL`, which the standalone fetch
command does not request by default; the pipeline does request it (see below), so pipeline
runs measure `land_value_per_acre` and whether to weight it is an open decision. `surface_water` is disabled because its direction is a conservation
judgement rather than a technical one: open water raises water-resource value but lowers
terrestrial habitat value. That decision belongs with the subject-matter lead, not the code.

### FLUCCS crosswalk

Level-1 codes are grouped before measuring area shares:

| Code | Class | Group |
|---|---|---|
| 1000 | Urban and built-up | developed |
| 2000 | Agriculture | working |
| 3000 | Rangeland | natural |
| 4000 | Upland forests | natural |
| 5000 | Water | water |
| 6000 | Wetlands | wetland only |
| 7000 | Barren land | other |
| 8000 | Transportation, communication, utilities | developed |
| 9000 | Special classifications | other |
| null or unmapped | — | unclassified |

Wetlands are reported separately and do not contribute to natural cover. This prevents a wetland
parcel from receiving two signals from the same mapped land-cover area.

## Named presets

`config/presets.toml` currently offers two named alternatives to the default weights:

- `habitat_wetland_focus` emphasizes natural cover and wetland (2.5 each), with connectivity
  and parcel size at 0.5 each.
- `low_assessed_value_connectivity` emphasizes lower assessed value per acre (weight 3.0) and
  proximity to protected land (1.5), with natural cover, wetland, and parcel size at 0.5 each.

Select either with `--preset`. Assessed value per acre uses `LND_VAL` divided by parcel acres;
it is a rough cost proxy, not a market sale price. The scoring parcel fields include `LND_VAL`.
The pipeline records the selected preset and standardisation method, and the viewer export
carries the current presets so users can switch without another pipeline run.

The pipeline records the selected preset and the standardisation method in the scored layer
(`scoring_preset`, `scoring_method`) and in the viewer export. The export also carries every
preset in `config/presets.toml` plus the defaults, so the viewer starts at the run's preset and
can switch to any other, or to custom slider weights, without a pipeline run.

## Standardisation

Three methods, set by `method` in the config or `--method`:

- **`percentile`** (default) — rank position rescaled to 0–1, ties sharing a rank.
- **`minmax`** — `(v − min) / (max − min)`.
- **`robust_minmax`** — clip to the 5th/95th percentile, then min-max.

A column with no spread standardises to 0.5 for every parcel rather than 0, since an indicator
that cannot separate parcels should be neutral rather than penalising. The scoring CLI
(`florida_mapper.score`) and the pipeline both warn when an indicator has one value across all
eligible parcels, because any weight it gets is consumed while changing no ranking.

### Why percentile is the default

Florida parcels are frequently whole PLSS sections, which are one square mile, or 640 acres. An
acreage column is therefore often a tight spike at 640 with a few large outliers rather than a
spread. In one measured 90-parcel sample, 84 parcels fell between 626 and 662 acres and the
largest was 3,489 acres. Min-max anchored the top of the scale to that single parcel and mapped
all 84 into 0.000–0.032 — the indicator stopped discriminating and acted as a one-parcel bonus.
Percentile placed the same cluster near mid-scale and kept it separable.

This matters more than the weights do. On that sample, renormalising one indicator while leaving
the weights untouched moved the ranking further than doubling the weights on two others did.
`tests/test_scoring.py::test_percentile_survives_a_spike_distribution_that_breaks_minmax` pins
the behaviour.

Standardisation is fitted on eligible parcels only, so an ineligible outlier cannot stretch the
scale for everyone else.

## Missing data

An indicator that is NaN for a parcel is dropped **for that parcel only**, and the remaining
weights are renormalised. It is never treated as a zero score, because "not measured" and
"measured as zero" are different claims and conflating them is the failure mode that produces
confident wrong answers.

Each scored parcel reports:

- `indicators_scored` — how many indicators were available
- `score_weight_coverage` — the share of total weight that was available

A parcel scored on half its indicators is therefore visible rather than silently comparable to a
fully measured one. A parcel with no measurable indicator is left unscored, not scored zero.

Area-share indicators carry a coverage column for the same reason. `lc_coverage_ratio` records
how much of the parcel the land-cover layer actually accounts for; below `--min-coverage`
(default 0.5) the land-cover ratios become NaN. Without this, a parcel the layer simply does not
reach would record `lc_natural_ratio = 0` and read as fully developed.

Parcels with no conservation land within the search radius (default 20 km) get NaN for
connectivity rather than an invented large distance, so "nothing nearby" is not scored as
"measured and far".

## Eligibility

Eligibility is applied before scoring and decides what can rank at all. It currently comes from
`prepare_parcels`, which sets `eligible_for_review = ~fully_protected`: parcels wholly inside an
existing managed area are excluded, while partial overlap is retained and carried as
`protected_overlap_ratio`.

That graded treatment is deliberate. Roughly a third of the records in FNAI's conservation-lands
layer are privately owned and about a fifth are conservation easements, where the underlying
parcel stays in private hands. A parcel at a weaker protection tier can still be a candidate for
stronger protection, so a blanket "any overlap is excluded" rule would discard some of the most
actionable targets.

### Use-code eligibility

`apply_eligibility` narrows the candidate set using the statewide `DOR_UC` code, configured
under `[eligibility]`. Eligible by default: `000` vacant residential, `050`-`069` agricultural
(cropland, timberland, grazing, groves), `097` outdoor recreational and high-water recharge,
`099` acreage not zoned agricultural. Excluded regardless: `080`-`089` governmental,
`091`-`096` utility, mining, right-of-way, submerged and waste, `098` centrally assessed.

`PA_UC` is county-defined and is never used for this.

`min_acres` sets a 5-acre area floor in the current config. The habitat gate also requires
10% combined natural cover and wetland. These thresholds screen out very small or mostly
non-natural parcels before standardisation and ranking.

The funnel is reported at every run - total, not fully protected, eligible use code, past the
area and habitat floors - because eligibility shapes the result more than the weights do and should never
be silent.

**Measured example.** A 2 km test AOI in urban Tampa returned 223 parcels: 147 single family,
31 residential common elements, 13 vacant commercial, the rest offices, hotels and government.
Zero passed use-code eligibility. Before this filter existed the model scored all 223 and
reported 45 as "high priority" - arithmetically correct and ecologically meaningless. A run
that produces no eligible parcels now stops with an explanation rather than a ranking.

## Parcel attributes and the fetch field set

The standalone fetch command requests `PARCEL_ID`, `PARCELNO` and `CO_NO` only by default; the
pipeline defaults to the wider `scoring` set below, because eligibility needs `DOR_UC`. The cadastral service
publishes 122 NAL fields, and the scoring step can use several of them.

```bash
uv run python -m florida_mapper.fetch --bbox ... --region <name> --parcel-fields scoring
```

This adds `DOR_UC`, `PA_UC`, `JV`, `LND_VAL`, `LND_SQFOOT`, `NO_BULDNG`, `OWN_STATE_` and
`ASMNT_YR`. The fetch command's default is unchanged, so existing fetch runs behave exactly as
before.

Two cautions carry over from the source documentation:

- `DOR_UC` is the statewide 3-character use code and is comparable across all 67 counties.
  `PA_UC` is county-defined, often blank, and must not be scored on.
- Blank string fields in this source come back as a single space rather than NULL, so strip
  before testing for emptiness.

Field population varies by county property appraiser. Several optional NAL fields — including
the conservation-value and special-assessment columns — were measured as entirely unpopulated in
one sampled county. Check population in the chosen county before weighting anything on them.

## Observed behaviour, first real run

Hillsborough River AOI, 2026-11-18: 1,538 parcels fetched, 1,074 eligible, scored 0.918 to
0.206 with equal weights on the four active indicators. Recorded here because several of these
are judgements to revisit rather than settled results.

**Equal weight is not equal influence.** All four indicators carried weight 1.0 and each
contributed a mean of 0.125, but their correlation with the final score ranged widely:

| Indicator | Standardised spread (sd) | Correlation with score |
|---|---|---|
| size | 0.289 | 0.775 |
| wetland | 0.179 | 0.708 |
| natural_cover | 0.274 | 0.495 |
| connectivity | 0.289 | 0.348 |

`size` drove the ranking more than twice as hard as `connectivity` at the same weight, because
influence depends on an indicator's spread and on how it correlates with the others. An
indicator that should matter needs a weight above 1.0, not merely inclusion.

**`natural_cover` was mostly wetland.** Of 22,782 "natural" acres in that AOI, 85% were FLUCCS
6000 wetlands, 13% upland forest and 3% rangeland. Since `lc_wetland_ratio` is also scored
separately, wetlands received roughly double weight. Making `NATURAL_GROUPS` exclude wetlands
would give four independent variables; it is a one-line change in `indicators.py`.

**Developed parcels outscored agricultural ones.** Among the 580 eligible parcels below 20%
natural cover, the 407 that were mostly agriculture averaged 0.413 while the 170 that were
mostly developed averaged 0.478. `natural_cover` treats both as equally "not natural", and no
other indicator separates them, so developed land won on size and proximity. This inverts the
project's own premise, which treats working agricultural land as a conservation target.

`lc_developed_ratio` is already computed and correlates only -0.379 with natural cover, so
adding it with `direction = "lower"` is a config entry, not new code. Agricultural land
(`lc_working_ratio`) should not be penalised.

Note that a weight cannot express disqualification. Contributions are non-negative and the
score floor is 0, so a "penalty" indicator pulls a score toward zero but never below it. A rule
such as "never surface a parcel more than half developed" belongs in `[eligibility]`, not in
the weights.

**Historical note on parcel size.** In a prior run without an area floor, 981 of 1,074 eligible parcels were under 5 acres (median 0.19), yet only 5 of the top 50 ranked parcels were. The current config now applies a 5-acre floor and a 10% combined natural-cover/wetland threshold.

## Historical scoring observations

The following Hillsborough River figures predate the current five-acre and habitat eligibility
thresholds and use an earlier connectivity-focused weighting. They are retained as historical
examples, not as current dashboard results. The 2026-12-02 run had a 20 km conservation buffer
(50 conservation features): 1,538 parcels, 1,074
eligible and scored, 215 / 322 / 537. Scores run from 0.165 to 0.934; High starts at 0.626
and Medium at 0.473.

**Percentile size rewards small lots in a pool of small lots.** Percentile measures a parcel's
rank among the eligible parcels, not its acreage. Half the eligible parcels are under 0.19 acres
and three quarters under 0.23, mostly vacant residential (`DOR_UC` 000), so a quarter-acre lot
ranks above most of the pool on size:

| Acres | 0.14 | 0.2 | 0.5 | 5 | 40 | 650 |
|---|---|---|---|---|---|---|
| `std_size`, percentile (current) | 0.16 | 0.57 | 0.88 | 0.91 | 0.98 | 1.00 |
| `robust_minmax` | 0.00 | 0.01 | 0.03 | 0.40 | 1.00 | 1.00 |
| min-max of log(acres) | 0.33 | 0.35 | 0.42 | 0.61 | 0.78 | 1.00 |
| percentile with `min_acres = 5` (93 eligible) | - | - | - | 0.00 | 0.73 | 0.98 |

Raising a weight pulls every score toward that indicator's standardised value, so a lot whose
`std_size` is above its current score gains score when the size weight rises. Moving size
from 1.5 to 3.0 in the preset raised the 616 eligible parcels of 0.15-0.25 acres from a mean of
0.475 to 0.484 and lowered those under 0.15 acres from 0.368 to 0.320. Rank, which is what
the classes use, still moves the expected way: parcels over 40 acres went from a mean rank of
34 to 30, and the 0.15-0.25 acre lots held 47 High places before and 37 after. This is visible
in the viewer as small residential lots' scores ticking up when the size slider moves right.

So percentile keeps size separable when parcels cluster at 640 acres, but in an AOI dominated by
small lots it compresses the gap between a half-acre lot and a ranch to 0.88 against 1.00.
123 of the 215 High parcels are under 5 acres, although none of the top 25 is. An area floor
removes the lots; `robust_minmax` or a log scale keeps them but restores magnitude, and a
per-indicator method would need a change to `scoring.py`, which today applies one method to
every indicator. Revisit the "area floor mattered less than expected" finding above with
these figures.

**Historical weight comparison.** Default and the earlier connectivity-focused weights selected the same
25 parcels in a different order (8 of the top 10 shared, 40 of the top 50); 178 of 1,074
parcels change class between them. Size stays influential even at weight 0, since the largest
tracts also rank well on land cost and natural cover: with size at 0 the top 25's median is
still 212 acres. Setting connectivity to 0 swaps 6 of the top 25, and setting size and
connectivity both to 0 swaps 9 and drops the top 25's median from 212 to 25 acres.

## Validation

There is no ground truth and no fitted parameter, so there is no accuracy metric. Two checks
apply instead.

**Weight sensitivity (Monte Carlo).** Re-run the ranking many times with randomly drawn weights
and record how often each parcel lands near the top. A parcel that ranks high under almost any
weighting is a robust recommendation; one that ranks high only under a particular weighting is
an artefact of that choice. This tests stability, not correctness — a model can be stably wrong,
so it does not substitute for checking the indicators themselves.

**External agreement.** Compare the ranking against Florida Forever Board of Trustees project
boundaries, which carry the state's own `RANK_CAT` priority. Two cautions: absence from a project
is not a negative label, since Florida Forever is a voluntary willing-seller programme; and
acquired portions move into the FNAI managed-areas layer, so the un-acquired remainder that
overlaps a candidate set can be small. Pooling several counties gives enough overlap to be
meaningful.

Florida Forever and any other published prioritisation must stay out of the indicator set. Using
one as an input and as a benchmark makes the comparison circular.

**Face validity.** Cheap assertions that catch gross pipeline errors: parcels adjacent to
conservation land should score above those that are not, and parcels with high natural cover
should outscore parcels that are mostly developed.
