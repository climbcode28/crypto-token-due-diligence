# Evidence and helper contract

Schema: **crypto-research-v1**. Methodology: **1.0.0**. Market/report helpers: **1.1.0**. Phase 4 adds
comparison, bounded discovery and explicit deep-work accounting; [discovery.md](discovery.md)
is the operational mode-specific interface. Use [methodology.md](methodology.md) for judgments and
[sources.md](sources.md) for provider-specific interpretation. Changes to behavior require a
versioned contract change and regression coverage when executable behavior is introduced.

## Representation and references

Persist UTF-8 JSON. Reject duplicate keys, non-finite numbers, ambiguous identity references and
unsafe artifact paths. IDs are nonempty strings unique within their collection. All internal
references resolve within the same run; derived-evidence dependencies form an acyclic graph.
Arrays preserve declared order; never use array position as asset identity.

Use RFC 3339 UTC timestamps with `Z`; accept source offsets and up to nine fractional digits,
normalize to UTC and retain the original timestamp string in evidence metadata. Unix seconds
and milliseconds must be mapped by the specific source contract, not guessed from magnitude.
Event times, candle starts/ends, source updates, retrieval and report assessment are distinct.

Financial quantities use finite **decimal strings** in normalized JSON (`"10.25"`, `"0"`, `"-2.5"`),
or `null`. Use Decimal internally for arithmetic; emit plain decimal notation without unit symbols.
Booleans are not quantities. Counts/limits/HTTP status are integers; flags are Booleans. Bound input
numeric length to 128 characters and reject unsupported exponents/NaN/Infinity before calculation.
Retain raw provider representation in captured evidence. Do not round input values for calculations.
Division uses a 50-significant-digit Decimal context, recorded as `precision_digits: 50`, with
the exact inputs and formula retained for reproduction of repeating ratios. Display rounding is
separate; it must not change an eligibility or validation decision.

Every unavailable quantity is `value: null` with a reason. A measured zero is `value: "0"` with
observed provenance. Do not turn null into zero, infer missing array elements, or pad missing bars.

### Availability, time and conflict are independent

| Field | Allowed values / rule |
| --- | --- |
| `availability` | `observed`, `unavailable`, `not_applicable`, `not_attempted` |
| `reason` | Required nonempty explanation unless observed; observed rows can explain a limitation. |
| `reason_code` | `null` when observed; otherwise `auth_required`, `host_denied`, `rate_limited`, `transport_error`, `unsupported`, `invalid_payload`, `unreadable_dynamic`, `no_data`, `identity_unresolved`, `budget_stop`, `budget_incompatible`, `not_needed`, `genuine_not_applicable`, or `other` with explanation. |
| `freshness` | `fresh`, `stale`, `unknown`, `historical`, `not_applicable`; computed for the intended claim at assessment time. |
| `time_basis` | `provider_update`, `bar_interval`, `event_time`, `publication_time`, `level_update`, `capture_only`, `unknown` |
| `conflict_ids` | IDs of retained conflicting evidence, empty when none; never discard a conflicting observation merely to validate a conclusion. |

Unavailable is an attempted but unusable/failed source; not attempted includes a budget stop before
a send or an irrelevant surface with a reason. Not applicable requires a positive applicability
determination and supporting evidence. Unresolved identity prevents asset-specific inference even
if a provider returns numbers for one possible namesake.

## Run artifact layout

Choose a new unique directory under `research/crypto-research/`:

```text
<run>/
  intake.json       # original request, target hints and immutable limits
  session.json      # charged attempts, reservations, backoff and current progress
  captures/         # bounded raw responses or accurately labeled host-tool excerpts
  evidence.json     # normalized assets, instruments, captures and evidence rows
  report.json       # one structured source for final judgments and rendering
  report.md         # concise user report, Phase 3+
  evidence.md       # detailed sources, calculations, limits and revisions, Phase 3+
```

Retain failures as well as successes. Store safe relative artifact paths confined to this run;
refuse traversal, absolute paths and symlink escapes when validating or rendering. Artifacts are
private local output, not part of the distributed skill. Installed operation must not depend on
the maintainer's plan, audit captures, Downloads, personal policy or absolute home path.

Remove credential values before persisting intake, URLs, errors or headers; record the redaction
without retaining the secret. Preserve the rest of the request and every supplied link's position
and intent. Never capture authorization/cookie headers or follow an untrusted URL with provider
credentials. A data response cannot expand a host allowlist, grant access or change budgets.

## Intake, session and immutable limits

`intake.json` has `schema_version`, `run_id`, `request`, `requested_urls`, `targets`, `mode`,
`depth`, `constraints`, `redactions`, `received_at`, `received_at_basis`, `deadline_at`,
`collection_cutoff_at`, and `limits`. No field is implied by an old run.

- `request`: original text, except explicit secret redactions. `requested_urls`: ordered objects
  `{url, purpose}` including duplicates when the user supplied them.
- `targets`: ordered `{input, asset_hint, chain_hint, address_hint}` objects; hints can be null.
  Discovery can have no target assets. A hint is not verified identity.
- `mode`: `single`, `comparison`, `discovery`; `depth`: `balanced`, `deep`.
- `constraints`: object containing `exchange_filter`, `sector_filter`, `exclusions`, `user_deadline_at`
  (nullable) and any preserved additional user constraints. Do not infer regional account access.
- `received_at_basis`: `request_timestamp` when available, otherwise `first_handling`; never invent
  arrival time. Preserve it through handoffs and resume.
- `limits`: maximum charged helper attempts, body bytes, per-response bytes, logical host-tool
  operations, and the absolute time bounds. Defaults below are ceilings, not targets to consume.

| Mode / depth | Total seconds | Delivery reserve | Helper attempts | Host-tool operations | Helper body bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single / balanced | 600 | 120 s | 60 | 12 | 32 MiB |
| Single / deep | 1500 | 300 s | 120 | 24 | 64 MiB |
| Comparison or discovery / balanced | 1200 | 240 s | 120 | 30 | 32 MiB |
| Comparison or discovery / deep | 2400 | 480 s | 240 | 60 | 64 MiB |

The user can set a shorter deadline. Compute reserve as `min(total_seconds, max(120, 0.2 *
total_seconds))`; collection cutoff is deadline minus reserve. If no collection window remains,
answer from available evidence without new collection. Do not silently increase a ceiling or
restart a run to refill it. These are not performance guarantees.

`session.json` records immutable run identity/limits; `attempts`; `reservations`; per-origin
`backoff_until`; and `status` (`collecting`, `reviewing`, `delivered`, `incomplete`). One coordinator
owns session mutations. Overlapping writes are forbidden until a tested serialization mechanism
exists; independent network responses can be fetched concurrently only through that coordinator.

Each attempt records `id`, `source_id`, `operation`, `started_at`, `finished_at` (nullable while
running), `status`, `http_status` (nullable), `charged_helper_attempts`, `charged_tool_operations`,
`response_bytes`, `provider_units` (map of named units to integer/decimal or null), and `capture_id`.
Charge before dispatch; failures, interrupted attempts, transient retries and redirect hops count.
An attempt charge is not a claim that an HTTP request reached the provider. Keep denial/transport
outcomes explicit. Lost workers retain their charge; budget never resets after a crash.

- Maximum 2 MiB per helper response within the remaining byte grant. Truncated or malformed
  responses do not supply complete JSON facts; preserve outcome and captured prefix separately.
- At most three concurrent helper reads globally and one per origin. Default pacing is at least
  one second between dispatches to an origin; stricter documented limits or server backoff prevail.
- Each helper attempt has a 15-second end-to-end deadline, shortened by the collection cutoff.
  Use a real deadline around connect/read, not only a per-socket idle timeout.
- One primary and at most one alternate for a missing fact. One transient retry total across them;
  do not retry 401/403, an unsupported schema, or a JavaScript shell as if transient. Honor 429
  Retry-After only when it fits the cutoff; without a usable hint, defer that origin for 60 seconds.
- Phase 2 follows **zero redirects** (within the design ceiling of two). A redirect is a typed
  unsupported outcome; it cannot expand the fixed source allowlist. Refuse private/local addresses
  before connecting and bind the TLS connection to the checked public address and original hostname.
- A logical web search, page open or browser navigation costs one host-tool operation; a batched
  call costs one per query/URL. This allowance does not pretend to count hidden browser requests
  or bytes. Capture tool outcomes separately from helper HTTP responses.
- Coinalyze additionally allows at most 40 documented units per rolling minute/key, and at most
  40 units/run balanced or 80 deep. Charge symbols for symbol-batched routes, not just HTTP calls.
  Record CMC credit telemetry when returned; no guaranteed public rate or dollar cost is claimed.
  dRPC send ceilings bound attempts, not provider compute units or account spending.

Reserve child grants from remaining parent attempts, bytes and time **before** handoff. No double
spending of a reserved grant. Reconcile actual use on return; if consumption is unknown, retain the
whole charge. Keep a child's stricter deadline/ceiling. If the supported child interface cannot
honor a fitting grant, do not launch: record `budget_incompatible`. The concrete Solana limitation
and EVM limits are in [sources.md](sources.md). The per-response byte ceiling also applies to child
reads; a request-count flag alone does not enforce it. Unenforceable byte limits block handoff before
dispatch, not after observing that a particular response happened to be small. Optional paid
credentials never create extra grants.

## Normalized evidence objects

`evidence.json` has exactly these top-level fields: `schema_version`, `run_id`, `assets`,
`instruments`, `captures`, `evidence`. Unknown top-level fields require a schema revision; provider
extensions belong inside a labeled `metadata` object and cannot affect validation implicitly.

### Asset

Required fields: `id`, `name`, `symbol`, `kind` (`native`, `issued`, `unresolved`),
`identity_status` (`verified`, `ambiguous`, `unresolved`), `provider_ids` (provider-to-ID map),
`deployments`, `official_urls`, `identity_evidence_ids`, `aliases`, `metadata`.

`deployments` entries are `{chain, address, status, evidence_ids}`; address can be null only for
a native identity. `status` is `verified` or `unverified`. Network/address comparisons follow that
chain's rules, not blanket lowercasing. Market identity does not prove every listed deployment.
If identity is unresolved, retain its input label and candidate IDs without choosing a canonical
provider ID. Native `deployments` may be empty when no chain-specific claim is made.

### Instrument

Required fields: `id`, `asset_id`, `venue`, `venue_product_id`, `market_type` (`spot`, `perpetual`,
`dated_future`, `dex_pool`), `base`, `quote`, `status`, `status_evidence_ids`, `observed_at`,
`contract_multiplier`, `funding_interval_seconds`, `metadata`. The last two are null for spot.
DEX entries additionally identify the exact verified chain/pool/deployment in metadata before
pool-specific assertions. A derivatives symbol never silently maps to its spot market.

### Capture

Required fields: `id`, `source_id`, `url`, `retrieved_at`, `http_status`, `outcome`, `transport`,
`artifact_path`, `sha256`, `bytes`, `truncated`, `attempt_ids`, `upstream_ids`, `metadata`.

- `outcome`: `usable`, `unusable`, `failed`, `not_attempted`. Transport: `http`, `host_tool`,
  `local_document`, or `synthetic`. HTTP status is null where not observed.
- `artifact_path`, `sha256` and `bytes` describe the exact saved artifact. All three are null when
  nothing was captured. `metadata.extraction_basis` distinguishes raw bytes, visible-page text,
  tool excerpt and synthetic fixture. Hashes of excerpts are not raw-response hashes.
- `upstream_ids` identify known shared data/claims. Empty means unknown lineage, not independently
  verified provenance. Identical underlying announcements/transactions count once analytically.
- A usable capture is only parseable source material; it does not prove every claim or its freshness.

### Evidence row

Required fields: `id`, `asset_ids`, `instrument_id` (nullable), `claim_type`, `text`, `capture_ids`,
`input_evidence_ids`, `availability`, `reason_code`, `reason`, `metric` (nullable), `conflict_ids`,
`metadata`. `claim_type`: `observation`, `source_claim`, `calculation`, `inference`, `gap`.

- Observations/source claims cite at least one usable capture. A source claim remains attributed;
  project promises are not observed delivery. Calculations cite their exact input evidence and
  formula/version. Inferences cite supporting evidence and a rationale. Gaps explain their scope
  and source attempts (if any). A gap never masquerades as an observed metric.
- `metric`, when present, contains `name`, `value`, `unit`, `scope`, `observed_at`, `window_start`,
  `window_end`, `time_basis`, `freshness`, `formula` (nullable), `precision`, `metadata`.
  Units specify quote/base currency, percent versus fraction, seconds, tokens or contracts as
  applicable. OI in contracts cannot become USD without multiplier/price evidence.
- For unavailable metrics, value is null; timestamp/window fields can also be null with reason.
  For observed quantitative rows, value and unit are nonnull. `scope` names the exact coverage:
  e.g. one venue, a captured book slice, or an aggregator's reported universe.
- Preserve disagreements as separate rows. A conflict can concern different periods or scope;
  do not average incompatible numbers to make it disappear.

### Illustrative metric fragment — not a complete report

```json
{
  "name": "spot_price",
  "value": "10.00",
  "unit": "USD",
  "scope": "synthetic:ATL-USD",
  "observed_at": "2026-09-01T12:00:00Z",
  "window_start": null,
  "window_end": null,
  "time_basis": "provider_update",
  "freshness": "fresh",
  "formula": null,
  "precision": 2,
  "metadata": {"synthetic": true}
}
```

## Time and calculation rules

Assess freshness at the report's `as_of`, not just initial retrieval. Source timestamps more than
five minutes beyond retrieval fail the current-data gate as clock conflicts, not fresh observations.
Historical records keep historical status; retrieval today does not make their measurement current.

| Data | Required time treatment |
| --- | --- |
| Price, bid/ask/spread, book snapshot | Provider observation no more than 15 minutes old for a current tactical assertion. |
| Current funding/OI | Provider observation within 60 minutes; a published funding period is separately dated and not relabeled “current.” |
| Candles | Completed intervals only, through the expected latest closed boundary for that interval; record gaps and source delay. |
| Catalyst / announcement | Publication time and event time/status separate; check near-term status in the current run. |
| Usage / supply / other slow evidence | Preserve exact measurement period, publication/update time and revisions; no blanket intraday TTL. |
| X sentiment sample | Record actual sample window/post dates; default latest 72 hours, with seven-day context clearly distinguished. |

Unknown source observation time stays null. HTTP Date, cache Age and retrieval can bound access
or expose stale delivery but do not establish the underlying observation time. A capture-only
number can be reported with that limitation; it cannot independently satisfy a freshness gate.
Kraken level timestamps support statements about those levels' last updates, not an invented
whole-book snapshot time. Prefer a genuinely timestamped alternate when that distinction matters.

For candles, freeze `closed_at_collection`, `closure_cutoff_at` and `closure_basis` in the normalized
row/series metadata. Completion requires an adapter-supported finality rule **at collection** and
`start + interval <= closure_cutoff_at`; the row must also belong to the requested market/window.
The cutoff cannot exceed the originating request's start time, requested window end, or a known
earlier provider snapshot time. Unknown snapshot time stays unknown; these conservative boundaries
do not manufacture an observation timestamp.

Kraken's final returned row is always excluded under its documented current-bar rule. For Coinbase's
unmarked candle arrays, conservatively exclude the newest returned interval and cap closure at its
start unless a separately verified provider finality contract establishes completion. This also
prevents a cached unfinished latest row from being promoted merely because time passed. If there
is no reliable completion basis, preserve the rows as raw evidence without completed-bar claims.
Record excluded row identifiers and the applied rule. A report rendered after an interval ends
cannot change `closed_at_collection`; that requires a new capture. Freshness is still reassessed
at report time, so a once-current series can become stale, never retroactively more complete.

Sort ascending, reconcile identical duplicates, and retain conflicting duplicates as a gap.
Validate `low <= open,close <= high`,
positive prices, nonnegative volume and expected field widths. Unexpected row counts are warnings,
not permission to invent dates. Limit a response to 10,000 candle rows as well as its byte grant;
an over-limit response is invalid, not silently truncated into apparently complete history.
Apply the disclosed requested time window after validation.

Supported initial calculations:

- Return percent: `100 * (end_price / start_price - 1)` with positive denominator and aligned
  closed timestamps/windows. Relative return percent: `100 * ((1 + asset_return/100) /
  (1 + benchmark_return/100) - 1)`. Do not call simple percentage-point subtraction this metric.
- Midquote: `(best_bid + best_ask)/2`; spread bps: `10000 * (best_ask - best_bid)/midquote`.
  Refuse crossed/invalid books and describe auction-only indications separately.
- Captured quote depth: sum `price * base_size` on each side within a stated midpoint band.
  It is a **lower bound** unless the contiguous source book covers both band boundaries. Level 1
  and five-level samples do not automatically prove full ±1% depth. Empty/failed books are not zero.
- Ratios require compatible periods, definitions and units and a nonzero denominator. Supply/FDV
  calculations state the chosen supply convention. Native non-USD quotes require a contemporaneous
  conversion observation; stablecoin parity is not an implicit conversion.

No RSI, volatility estimate, chart-pattern detector, scoring engine or untested forecasting formula
is mandatory. Adding one later needs a research purpose, defined inputs and regression coverage.

## Report source and validation gates

`report.json` required fields: `schema_version`, `methodology_version`, `run_id`, `as_of`, `mode`,
`depth`, `research_status`, `summary`, `regime`, `assessments`, `screen`, `coverage`, `review`,
`evidence_path`. `evidence_path` resolves to this run's validated `evidence.json`.

- `summary`: text plus `evidence_ids`; a synthesis is labeled interpretation, not a new observation.
- `regime`: `{summary, evidence_ids, limitations}` shared across assets; no broad letter grade.
- `assessments`: one per requested/selected asset, each with `asset_id`, `neutral_takeaways`,
  `horizons`, `scenarios`, `catalysts`, `risks`, `gaps`, `ranking`, and `review_status`.
- Every takeaway/risk/gap is `{text, evidence_ids}`. An input that remains unresolved still has an
  asset row and a gap; it is not silently dropped from comparison.
- `horizons` contains exactly `1-3D`, `1-3W`, `1-3M`; each is `{outlook, confidence, rationale,
  evidence_ids, critical_input_status, invalidation}`. Outlook is `favorable`, `mixed`, `unfavorable`
  or `insufficient_evidence`. Confidence is `high`, `medium`, `low`, or null only for insufficient
  evidence. `critical_input_status` maps the required inputs to `adequate`, `limited`, or `missing`
  with evidence IDs and reasons. A missing critical input requires abstention for that horizon.
- `invalidation`: `{text, evidence_ids, levels}`; each optional level supplies value/unit/window
  and calculation/source IDs. Empty levels are valid; invented levels are not.
- `scenarios`: entries with `horizons` (one or more of the three IDs), `bull`, `base`, `bear`.
  Each condition is `{text, evidence_ids, levels}`. Cover all assessable horizons; shared conditions
  can cover several. No probabilities field in v1. Unsupported horizons can have no scenario and
  a referenced gap; do not invent three forecasts merely to fill fields.
- `catalysts`: `{name, event_start, event_end, timezone, status, checked_at, evidence_ids}`;
  status is `scheduled`, `completed`, `delayed`, `cancelled`, or `unconfirmed`. Missing dates are null;
  unconfirmed items are narrative, not a scheduled catalyst.
- `ranking`: null outside a ranked discovery result or `{rank, reason, comparison_evidence_ids}`.
  Rank is a positive integer; equal ranks require an explicit tie explanation, not hidden decimals.
- `review`: `{status, strongest_bear_case, checks, revisions, unresolved_evidence_ids}`. Checks are
  `{claim, outcome, evidence_ids}` with `checked`, `unavailable`, or `not_attempted`. Revisions record
  field, previous value, new value, reason and supporting IDs. Preserve preliminary conditions in
  the review record even when there was no material change.
- `coverage`: required/optional surfaces with `{surface, asset_id, required, availability, reason,
  evidence_ids}`; `asset_id` null denotes a shared regime/source surface. No flags implying “safe.”

`screen` is null in single/comparison mode. Discovery derives `{version,input,requested_universe,source_ids,source_population,as_of,filters,
thresholds,pages,pages_requested,pages_received,unique_assets_seen,deduplicated_assets,candidates,
shortlisted_ids,status,limitations}`; see [discovery.md](discovery.md) for the exact screen input. Candidates record `asset_id`, eligibility `eligible/excluded/unknown`,
reason/evidence IDs, review stage and final disposition `ranked/watch_only/rejected/unexamined`.
Counts derive from records; retain page failures and deduplication mappings. Screen status is
`complete_within_scope` or `partial`; neither means comprehensive market coverage.

### Mechanical gates versus analyst review

The report validator checks types, unique references, identity/market links, timestamp/quantity
rules, calculations, critical-input abstention, and consistency of report/coverage/screen status.
Unresolved asset identity forbids directional outlooks, ranking and asset-specific price levels.
Stale/unknown critical current price withholds affected tactical conclusions. Reviewed status
requires all requested core work and the challenge to reach their stopping rules; provisional
views cannot have High confidence. A partly unexamined universe cannot yield a completed screen.

It also checks that the requested assets/horizons are represented, material report fields cite
evidence, files stay in the run, and no grade/probability fields are smuggled into this schema.
It does not certify that a cited source proves a statement, a sampled market is honest, or the
chosen critical-input labels are sensible. The analyst must review those semantic judgments.

Manual acceptance cases before executable fixtures: a native asset; a namesake collision;
unavailable versus inapplicable derivatives; old quote with current retrieval; missing small-cap
liquidity; shared-upstream apparent confirmation; mixed horizons; contradictory supplies; a
current-bar-only series; an unfinished bar captured before its close but rendered afterward; a
completed screen with zero favorable candidates; and a truncated scan.
Expected behavior follows the explicit rules above and the examples in methodology.md.

## Implemented market helper boundary — Phase 2

`scripts/market_data.py` uses only the Python 3.10+ standard library. The execution host must provide
POSIX `flock` and `setitimer` (tested on macOS); no Windows runtime claim is made. The single-writer
lock prevents concurrent run mutations and releases on process exit. Requests run sequentially.
There is no new dependency, private configuration file or automatic environment sourcing. The
coordinator sources its existing private environment in the same shell when requesting provider
preflight; public market adapters do not use credentials.

```text
market_data.py init <intake.json> --run <new-run-directory>        # offline, create limits once
market_data.py fetch <request.json> --run <run> --allow-network    # public adapter + at most one retry
market_data.py inspect --run <run> [--as-of <UTC-timestamp>]        # offline facts/usage, freshness view
market_data.py resolve <selection.json> --run <run>               # offline candidates, no fuzzy merge
market_data.py calculate <calculation.json> --run <run>           # offline, save formula/input references
market_data.py handoff <provider.json> --run <run> --allow-network # offline preflight; does not launch RPC
```

Use `-` instead of any input filename for JSON stdin. Output is JSON. Exit 0 means a usable operation;
exit 2 means a partial operation, ambiguous/candidate identity or blocked handoff; exit 1 means invalid
input/state. A partial market page can still contain usable assets and prices (e.g. unknown max supply).
Callers inspect returned evidence and reason codes, not just exit status. Invalid input sends nothing.
Phase 3 added `report.py`; Phase 4 helper version 1.1.0 adds typed bulk-page observations and
`screen`. Existing HTTP endpoints, finite limits and focused-provider boundaries remain the same.

### Input examples and actual fields

An init input requires `request` and ordered `targets` (`[]` allowed for discovery). Optional fields
are `requested_urls`, `mode`, `depth`, `constraints`, `received_at`, and lower `limits`. It generates
the run ID and resolved time/limit fields; callers cannot supply a reused ID or enlarge the defaults.
`received_at` is the original handling timestamp; if omitted, it is the current first-handling time.
`limits` keys are `helper_attempts`, `host_tool_operations`, `body_bytes`, `response_bytes`. Preserve
the original request clock rather than omitting it on a handoff. Input JSON is limited to 2 MiB;
session/evidence storage allows larger bounded local artifacts (64/128 MiB).

```json
{
  "request": "Research BTC and explain its main downside risks.",
  "targets": [{"input": "BTC"}],
  "mode": "single",
  "depth": "balanced"
}
```

Fetch fields: `source_id`, `operation`, `asset_ids` (default `[]`), `instrument_id` (default null),
`parameters`, optional `fact_id`. Only the source/operation pairs below exist. Every URL is built
from fixed hosts and validated parameters; inputs cannot provide a URL, header or credential.

| Source / operation | Parameters |
| --- | --- |
| `coinmarketcap / markets` | `start` (1–10001, default 1), `limit` (1–250, default 100); USD fixed. |
| `coingecko / markets` | `page` (1–40), `per_page` (1–250), optional `ids` (up to 50 canonical IDs); USD/market-cap order fixed. |
| `kraken` or `coinbase / identity` | `product_id`, canonical `base`, `quote`; exactly one existing selected `asset_id`. |
| `kraken` or `coinbase / ohlcv` | Existing `instrument_id` and its `asset_id`; `start`, `end`, `interval_seconds`. Coinbase ≤300 intervals per request. |
| `kraken / book` | Existing instrument/asset; `count` (1–500, default 100). |
| `coinbase / book` | Existing instrument/asset; `level` 1 or 2 (default 2). |

Kraken supports 60/300/900/1800/3600/14400/86400 seconds; Coinbase supports
60/300/900/3600/21600/86400. Weekly candles are not implemented. No auto-pagination, automatic research judgments, X/derivatives adapter or arbitrary project-site
fetcher is provided. Explicit bounded pagination feeds the offline `screen` action; final ranking
remains an analyst judgment validated by `report.py`.

```json
{
  "source_id": "coinmarketcap",
  "operation": "markets",
  "parameters": {"start": 1, "limit": 5},
  "fact_id": "initial-market-page"
}
```

Pass the **same `fact_id`** to an alternate for the same missing fact. Source/retry charges persist
across CLI invocations: at most two source IDs and one transient retry shared between them. Without
`fact_id`, the exact operation/parameters derive its identity; that only deduplicates exact repeats,
so the coordinator must connect cross-provider alternatives explicitly. An already completed fact
is not re-fetched. An empty or otherwise partial result keeps its remaining alternate allowance;
it is not marked complete merely because its payload parsed. A deliberately new time observation requires a new fact ID and consumes the same
remaining run grant; it does not reset budgets. Historical failed attempts remain in the ledger even
if a retry succeeds. One-time `init` plus an intake digest prevents accidental deadline/cap changes.

Provider-qualified asset IDs such as `coinmarketcap:1` and `coingecko:bitcoin` remain separate until
the analyst establishes equivalence. `identity_status: verified` on these rows means the **provider
listing**, recorded in `metadata.identity_scope`; it does not establish the user's intended ticker,
official project links, or deployment. Native BTC/ETH/SOL IDs have no fabricated contract. Other
asset kinds remain unresolved until supported. Changed name/symbol/ID mapping is rejected for explicit
migration review, not silently merged.

Resolve input: `{query, provider_id?, chain?, address?}`. A unique ticker/name is a `candidate`; only
an explicit canonical provider ID selects it. Multiple namesakes remain `ambiguous`. Chain/address
filters require a paired, already verified deployment and preserve address case. This helper does
not ingest or independently verify deployment attestations. Venue `identity` maps an explicitly
selected provider listing using returned product/base/quote fields, preserving
`mapping_basis: explicit_provider_selection_and_exchange_symbols` and `deployment_verified: false`.
An analyst must still check any consequential ticker/venue ambiguity before using that mapping in
a directional report; symbol matching is not project identity verification.

Normalized OHLCV/book observations use the common evidence envelope with `metric: null` and
`metadata.kind: ohlcv` or `book`. Series metadata contains sorted `rows` (start/end/OHLC/base volume,
`closed_at_collection`), requested window/interval/base/quote/source, Kraken `cursor`, closure basis
and cutoff, excluded rows, gaps, conflicting intervals and `through_latest_closed`. Book metadata
contains ordered aggregate bids/asks, quote/base, snapshot time when known, source timestamp,
level times or order counts, sequence, retrieval, freshness and `contiguous` slice semantics.
Raw captures retain excluded/bad rows. Invalid payloads do not partially merge new asset records.

Calculation input: `{operation, evidence_ids, start?, end?, band_bps?}`. `return` takes one series,
`relative_return` two series with aligned closed endpoints/currency, `book` one book (default band
100 bps), and `ratio` two compatible scalar metrics with known matching periods and nonzero divisor.
Return windows use **closing timestamps**. Missing intermediate bars or endpoints reject the
calculation. A stablecoin quote is not USD. No implicit FX conversion is implemented.

Each calculation saves an evidence row with input IDs, formula/version and the result in
`metadata.result`; book results retain separate midpoint, spread and depth units/coverage.
`inspect` refreshes freshness/series coverage in its output without promoting excluded bars or
rewriting the captured evidence. Calculated historical numbers do not authorize current price levels.

### Provider preflight and focused-handoff records

Input: `{family, provider?, chain_id?, configured_chain_id?, policy_reviewed?}`; CLI network opt-in
is still explicit. `family` is `evm` or `solana`; provider is `auto` (default), `public`, or `drpc`.
For EVM, read current policy first, set `policy_reviewed: true`, and include `chain_id`. A configured
EVM endpoint also requires `configured_chain_id` from trusted setup context. This is an offline
context check, not an on-chain chain-ID proof. The configuration functions run in an isolated
process with inherited environment and return no endpoint/key values. Nothing is sourced or changed
implicitly; caller examples are in sources.md.

Market helper 1.1.1 reuses maintained EVM `provider_availability`/`selected_endpoint` without a
forced endpoint variable: chains 1/56/8453/4663 select `ETHEREUM_DRPC_URL`/`BSC_DRPC_URL`/
`BASE_DRPC_URL`/`ROBINHOOD_DRPC_URL`, respectively. It retains the explicit configured-chain
context check and uses Solana broad
`public_config`; it does not use the retired Solana selection path or copy collector implementations.
Tests use synthetic environment values. `ready`, zero requests and `provider_tested: false` prove
only local configuration. A wrong/unknown configured-chain context remains unavailable. Public/free
selection and missing-key fallback use existing specialist behavior.

Every handoff currently records `not_attempted` because supported collector byte interfaces cannot
enforce all parent grants. `session.reservations` holds the handoff ID, family, safe provider check,
original receipt/deadline/cutoff, required/remaining grant, reason, and a result with empty evidence
and zero actual consumption. Nothing is reserved or sent for a blocked launch. Future executable
handoffs must add tested reserve/reconcile behavior before using `reserved`/`unknown` states; it is
not claimed implemented now. Existing diligence engines/versions and private configuration remain
unchanged. Phase 3 uses host-tool counter fields for explicit reservations; it does not automate browsing.

## Implemented report interface — Phases 3–4

`scripts/report.py` imports the sibling market helper's strict JSON, Decimal, path, redaction and run
locking functions. All report commands are **offline**; no arbitrary URL is fetched by this script.
Python 3.10+ and the same POSIX runtime apply. File/stdin input is capped at 2 MiB. No new dependency.

```text
report.py reserve <host-request.json> --run <run>
report.py record <evidence-bundle.json> --run <run>
report.py validate <report-input.json> --run <run>
report.py render <report-input.json> --run <run>
```

Use `-` for JSON stdin. Exit 0 means success, 2 a reservation budget/backoff stop, 1 invalid
input/evidence/report. Detailed local errors deliberately do not echo requests, private paths or
exception traces. A valid incomplete report exits 0 and retains `research_status: incomplete`;
successful rendering never upgrades its research status.

### Host-tool accounting and excerpt ingestion

Reserve one operation **before** each logical search, page open or browser navigation. The request
is `{source_id, operation, url, fact_id, retry?, fact_scope?}`. `url` identifies the actual source/target or search
URL; tool-specific query details belong in the capture metadata. Each URL/query in a batch needs
its own reservation. The response supplies `attempt_id` and the original collection cutoff.
Failed/interrupted reads retain their operation charge. No helper HTTP attempts/bytes are charged
for a host tool's hidden subrequests; these are separate bounded ledgers.

The same `session.facts` ledger is shared with helper HTTP reads. A `fact_id` permits at most two
distinct sources and one transient retry across both transports, after a recorded
`rate_limited`/`transport_error`. A completed fact is not fetched again under that ID. Rate limits
block same-origin reservations until recorded `retry_after_seconds` (default 60); the coordinator
waits only if it fits the original cutoff. No script sleeps or dispatches browsing implicitly.
When continuing a helper fact, omit `fact_scope` to inherit its immutable signature. For a host-first
fact that may later use a helper alternate, set `fact_scope` to that helper's `{operation,asset_ids}`
signature, plus `window: parameters` for OHLCV. The browsing `operation` still describes the tool
action. A different fact ID must represent a genuinely different fact or observation, never a budget
reset. Usable host captures with an attached gap keep the fact partial; merely parsing a page need
not complete the fact. Backoff is shared by hostname while HTTP/tool counters remain separate.

Record input has `captures`, `evidence`, and optional new `assets` / `instruments`. Evidence, assets
and instruments use the full normalized objects above. Existing IDs cannot be overwritten; retain
new observations and conflicts separately. A verified listing still needs report-level target
resolution. For an unresolved input add one `kind: unresolved`, `identity_status: unresolved` asset
with empty provider/deployment/identity lists and a gap; its `id` is caller-selected and unique.

Each capture input is `{id, source_id, url, retrieved_at, outcome, transport, excerpt, upstream_ids,
metadata}` with optional `attempt_id`, `failure_code`, `retry_after_seconds`, `truncated`:

- `transport`: `host_tool`, `local_document`, or `synthetic`. Raw HTTP responses are owned by
  `market_data.py`; record never labels a browser excerpt as original HTTP bytes.
- `excerpt`: actual permitted visible text, or null when none was captured. `usable` requires text.
  Preserve observation/publication time, query/sample scope and truncation in evidence metadata.
  Inaccessible shells are unusable, with a typed gap rather than fabricated numerical evidence.
- Host captures require the matching source/URL reservation and cannot reuse a completed attempt.
  `failure_code` records a failed tool outcome. `record` generates a relative excerpt filename,
  SHA-256 and byte count after redaction. Each excerpt is at most 2 MiB.
- Local documents use their public provenance URL when available, with local acquisition and
  original file provenance in metadata. Do not invent a public URL for a private attachment:
  use an explicit public-safe provenance identifier such as `https://local.invalid/document-id`
  and label it a local document; the saved excerpt, not that placeholder, supports the claim.
- Synthetic transport requires `constraints.synthetic: true` on the fixture run and is visibly
  labeled in the report. Never use that flag for actual research or browse `.invalid` fixture URLs.
- `metadata.role: official_website` or `exchange_identity` identifies an analyst-checked identity
  source. It is an attestation about inspected content, not automatic proof based on a hostname.

Before saving, the script checks references, graph cycles, asset/instrument links, missingness,
quantities and calculations. Each captured artifact is hash-checked again before reporting.
Arbitrary source text is stored and Markdown/HTML-escaped, not executed or promoted to instructions.

### Actual single-token report fields

Use the report source contract above, with these concrete additions/clarifications:

- For `mode: single`, `screen` and assessment `ranking` are null, exactly one intake target and
  one assessment are required. Comparison/discovery additions are specified in [discovery.md](discovery.md);
  all modes reuse the following evidence and horizon gates.
- Assessment adds `identity: {target_input, status, rationale, evidence_ids}` and nullable
  `primary_market: {instrument_id, evidence_ids}`. The identity input must equal the retained
  target; status is verified/ambiguous/unresolved. A provider listing alone cannot pass intended
  identity: cite checked official or exchange identity material for the selected asset. Resolve
  namesakes semantically; the validator cannot infer ownership from equal ticker strings.
- Primary market must be that asset's spot instrument. Its evidence IDs should include a dated
  price metric or timestamped book so the renderer displays actual reference price or bid/ask,
  currency, source coverage and observation time. An aggregator quote is labeled as such, never
  attributed to a venue's execution price.
  Every displayed quote must match the assessed asset and instrument quote currency; books must
  match that exact spot instrument. Empty, crossed, misordered or nonpositive books fail validation,
  and book source/retrieval timestamps must retain capture provenance.
- Each horizon's `critical_input_status` has exactly `identity`, `price`, `structure`,
  `market_quality`, `benchmark`, `catalysts`, `additional_lens`. Each value is
  `{status: adequate|limited|missing, reason, evidence_ids}`. A gap cannot establish an adequate
  input. Directional views need verified target identity and fresh observed target price or
  timestamped spot book; capture-only/unknown times do not pass. Adequate candle structure needs
  closed bars through the latest expected boundary without hidden gaps. Explain narrow limitations.
  Limited market quality caps a supported conditional view at Low confidence; genuinely missing
  quality requires abstention. Long-horizon sufficiency still needs analyst assessment of actual
  history and relevant supply/adoption evidence; a few hourly bars cannot establish months of trend.
- `invalidation` and each bull/base/bear condition are `{text,evidence_ids,levels}`. A level is
  `{value,unit,window_start,window_end,evidence_ids,basis}`; basis is `reference_low`,
  `reference_high`, or `attributed_analysis`. Highs/lows reproduce from identified completed series;
  attributed levels require a `source_claim` with matching `metadata.level` containing value/unit/
  window. No untyped forecast/probability/grade fields are accepted.
- The `coverage` array accounts for each surface per assessed asset, allowing shared null-scoped
  outcomes in multi-asset reports: coinmarketcap, coingecko, spot, regime,
  coinalyze, derivatives, official_website, official_x, public_sentiment, token_economics, catalysts,
  onchain. Each receives actual evidence or a concrete unavailable/not-applicable/not-attempted
  explanation. Named sources are not mandatory successful reads. Required surface gaps force
  incomplete status; optional failures remain explicit and do not imply adverse or neutral data.
- `review` also requires `preliminary_scenarios`, an array of the same scenario objects. Preserve
  actual initial conditions before final judgments; do not reconstruct them afterward. Review status
  is `complete`, `partial`, or `not_started`. Check outcomes are checked/unavailable/not_attempted.
  A checked claim needs observed evidence. Material revisions preserve previous/new values/reason.
- All material prose objects require evidence IDs. The analyst separately verifies that each
  citation supports the stated claim, distinguishes source claims from observations, and discloses
  important gaps in the concise report. Metrics embedded in prose are not mechanically parsed.
  Keep price details in the market block and avoid repeating the strongest bear case in `risks`;
  that array may be empty when there are no distinct additional risks.

Production validate/render use the actual clock to recheck freshness, regardless of input `as_of`;
render stamps its output source with that assessment time. `--as-of <timestamp>` is permitted only
for explicitly synthetic fixtures. Re-rendering does not upgrade bars excluded at collection.
Calibrated time-series analysis, custom forecast formulas and semantic truth certification are outside
the validator; deterministic supported calculations are recomputed from their retained inputs.

Rendering writes `report.json`, `report.md` and `evidence.md` from one source, then `delivery.json`
last with hashes of all three plus `intake.json`, `evidence.json`, and `session.json`. The session is
set to `incomplete` or `delivered`, with `last_delivery_at`; its final state also appears in the memo.
A missing/mismatched manifest
means an incomplete or outdated artifact set: re-render before sending. Validation failures occur
before replacing delivery files. Copy the rendered report into chat rather than rewriting it.
Word count is an advisory check (450–650 normally); incomplete/simple reports may be shorter.
