# Comparisons, bounded discovery and deep research

Workflow/helpers **1.1.0**; screening heuristics **1.0.0**, unchanged from methodology 1.0.0.
Use the same saved evidence, identity gates, freshness rules and one-clock budget as single-token
research. These helpers organize evidence and validate reports; they do not discover semantic truth,
choose investments or automatically populate a complete research report.

## Choose the mode and breadth

- A supplied list selects `comparison`. Preserve every occurrence in order, including duplicates,
  unresolved names and distinct chain/address hints. Resolve provider identities before merging
  evidence. Use an unresolved asset stub and referenced gap when needed; never borrow a namesake's
  price, fundamentals or adverse outlook. Reuse evidence for verified duplicate requests, keeping
  separate output rows and explaining the duplication.
- An explicit opportunity search selects `discovery`, cross-exchange by default. An exchange name
  supplied merely as an example is not a filter. Record an actual exchange/sector restriction in
  `constraints.exchange_filter` / `sector_filter`. Kraken absence is not a global exclusion.
- For discovery, request up to 500 circulating-market-cap assets, or 1,000 in deep mode, and up to
  100 additional documented **spot-volume** leads. Start with CoinMarketCap; use CoinGecko as the
  bounded alternate or corroborator. Avoid overlapping bulk queries. There is no automated public
  spot-only volume adapter: use an accessible documented spot-volume screen through reserved host
  reads, or state that the supplement was unavailable/not attempted. Aggregate turnover can seed
  investigation but cannot pass the spot-volume test. Do not claim whole-market coverage.
- A smaller universe is legitimate when requested or imposed by access/time. State the requested
  population and actual rows/pages, not an invented full-universe count. Begin with the broad pass;
  investigate the strongest evidence-bearing leads before spending the allowance on marginal names.

## Collection and screening

Create the ordinary intake with `mode: discovery` and `depth: balanced|deep`. Fetch bounded pages
with `market_data.py fetch`; CoinMarketCap uses `start`/`limit`, CoinGecko `page`/`per_page`.
The helper saves `universe_page` observations for unfiltered bulk pages, including actual provider
IDs, page offset, limit, observation/retrieval time and exhaustion. A failed page retains its gap.
For these page snapshots `observed_at` records when membership was retrieved; it is **not** a price
observation timestamp. Page snapshots and screening turnover/status facts older than 24 hours need
refreshing. Book quality still needs a source timestamp within 15 minutes.

Use saved provider IDs to deduplicate pages, never ticker equality. Reconcile cross-provider aliases
with primary identity evidence. Document wrapped exposures separately; do not merge independent
migrations or bridged deployments based on their labels. An alias requires observed evidence naming
both identities, a canonical ID in the population and a one-hop mapping. No market-cap floor applies.

Record source-backed screening facts for each examined asset, using `report.py record`. Classification
and market history require evidence: a provider's date-added field is not 90 days of usable OHLCV.
A unavailable fact gets a typed gap, not a false/zero replacement. A confirmed delisting differs from
an inaccessible exchange page. The broad pass can be partial; do not fabricate facts for 500 assets
or spend the entire deadline trying to normalize every name.

Default eligibility requires:

- A confirmed active CEX spot instrument; spot turnover of at least $2,000,000 per day and at least
  $250,000 on a material active pair. Retain venue coverage, USD conversion basis and observed period;
  avoid duplicate aggregator totals or derivative contracts. With an exchange filter, verify a
  material qualifying pair on that exchange. These thresholds do not imply executable depth.
- At least 90 days of usable market history. Short histories are speculative watch items.
- Exclude stablecoins, leveraged/inverse products, tokenized non-crypto assets, inactive markets and
  duplicate wrapped exposures unless requested. Memecoins and small caps use the same evidence rules.

Overrides must originate in the request and be recorded in immutable intake:
`constraints.screen_thresholds: {history_days, spot_volume_usd, pair_volume_usd}` (decimal strings
for USD); `include_categories: [stablecoin|leveraged|tokenized_noncrypto|wrapped]`; and `exclusions`
as resolved asset IDs. Show overrides in the report/memo. Classification and aliases remain analyst
attestations supported by captured evidence, never inferred guarantees.

## Screen helper interface

`python3 scripts/market_data.py screen screen-input.json --run /path/to/run` is offline. It writes
`screen.json`, returning all counts, dispositions and bounded shortlist IDs. No network calls or
fresh budget are created. `--as-of` is restricted to explicitly synthetic fixtures. Retain input
and final screen in the report so validation can reproduce eligibility at delivery time.

A screen input has exactly:

```json
{
  "requested_universe": {"market_cap": 500, "spot_volume": 0},
  "pages": [],
  "facts": [],
  "deduplications": [],
  "lead_order": [],
  "limitations": ["Collection has not begun; no spot-volume supplement was attempted."]
}
```

This empty example returns a **partial** screen; it is not a completed 500-asset search.
For a supplied unordered packet, set market_cap/spot_volume to zero and add
`requested_universe.candidate_packet` with its bounded population. Use page basis `candidate_packet`;
never label an unordered list as a ranked market-cap page. Across all three streams the total cap
remains 600 balanced / 1,100 deep, with the original 500/1,000 cap-ranked and 100 volume-lead limits.
This permits truthful supplied/partial evidence without expanding a collection grant.

- `pages`: `{source_id,basis,offset,limit,evidence_id}`. Basis is `market_cap`, `spot_volume` or `candidate_packet`;
  offsets are zero-based and contiguous within each stream; limits are 1–250. Include attempted
  failed pages referencing their gaps; disclose unattempted remainder. `source_population` counts
  received rows and pages by provider/basis. Short observed pages mark source exhaustion. An empty
  first page is an incomplete capability outcome, never proof of no crypto assets.
- A manually captured page uses observation metadata
  `{kind: universe_page,source_id,basis,offset,limit,asset_ids,observed_at,exhausted}` and the same
  asset IDs on its evidence row. Capture the actual membership/order and methodology, not a list
  assembled from remembered tickers. Retain failed primary attempts in the evidence ledger even
  when an alternate supplies the page; the screen's population counts the selected usable page once.
- `facts`: one per examined identity,
  `{asset_id,facts_evidence_id,lead_evidence_ids,book_evidence_ids,concentration_evidence_id}`.
  A missing/unavailable `facts_evidence_id` is a referenced typed gap. Omit the record entirely for
  unexamined assets. Empty lead/book arrays and null concentration preserve those gaps.
- The screening observation's metadata has exactly
  `{kind: screen_facts,category,sector,history_days,volume_scope,spot_volume_usd,pair_volume_usd,
  material_instrument_id,active_spot_instrument_ids,observed_at}`. Category is `crypto`, `stablecoin`,
  `leveraged`, `tokenized_noncrypto`, `wrapped`, or null; sector/history/quantities/time can be null.
  `volume_scope` should be `spot`, `aggregate_unknown`, or `derivatives`; only spot passes. An empty
  active-instrument list asserts no confirmed active spot market in the captured evidence. Use null
  when market status is unknown; preserve separately observed category/history facts with other
  unknown quantities as null. This retains known exclusions without asserting a delisting.
  Each supplied active instrument needs observed status evidence. Finalized evidenced exclusions
  (including duplicate exposure) do not require redundant market facts to complete screening.
- Concentration uses an observed row with metadata
  `{kind: market_concentration,largest_venue_share,scope: spot,observed_at}`. Share is a decimal in
  [0,1]; the row's prose/capture identifies total turnover, venues and sample. Concentration is a
  material risk to explain, not an automatic exclusion. Unknown concentration is a quality gap.
- `deduplications`: `{asset_id,canonical_asset_id,kind,evidence_ids}`, where kind is `same_asset`
  or `wrapped_exposure`. Every alias remains visible with an exclusion reason. Duplicate provider
  pages are deduplicated automatically by exact ID; different provider IDs need this verified link.

## Bounded candidate funnel and final ranking

Promote the union of comparable relative strength, actual volume growth and verified future catalysts.
No 24-hour-gainer-only rule, invented historical baseline, mandatory filled shortlist or numeric grade.
Each source-backed lead is a `screen_lead` observation with the candidate asset ID and one metadata form:

- Relative strength: `{kind,basis: relative_strength,window_start,window_end,asset_return,
  benchmark_return,quote,benchmark_asset_id}`. Decimal returns are percentages from identical
  windows and quote currencies. Use captured closed series and the calculation helper when available;
  retain published window definitions when using a reported comparison. Positive relative performance
  is a lead, not a favorable outlook. Do not treat USDT and USD as implicitly interchangeable.
- Volume: `{kind,basis: volume_change,current_start,current_end,baseline_start,baseline_end,
  current_volume_usd,baseline_volume_usd,scope: spot}`. Equal-duration, nonoverlapping observed windows;
  positive baseline; current volume must exceed baseline. Missing history means no volume-growth lead.
- Catalyst: `{kind,basis: catalyst,event_at,checked_at,status}`. Only a scheduled event rechecked this
  run and within 90 days promotes a lead. Capture official status, not a recycled rumored date.

`lead_order` must contain every eligible lead once, in the analyst's reasoned review priority.
Explain prioritization in `limitations`; the helper retains the first ten balanced or twenty deep,
with remaining leads visibly unranked. Share one BTC/ETH regime snapshot. Stop expanding at the
original collection cutoff. Do not promise full single-token depth for every universe member.

Before **any** discovery ranking, verify identity, current price, all three horizon views, a fresh
spread and full contiguous ±1% depth band, and spot-volume concentration. A shallow captured book
is a lower bound, not proof of full depth. These are evidence gates, not a claim that any particular
spread, depth or concentration is acceptable: examine sizes/spread and explain adverse quality.
The book must belong to a confirmed active spot instrument satisfying the exchange constraint.
Unknown or stale quality keeps a candidate unranked/watch-only. A supported unfavorable horizon
is different from an unknown horizon. Do not force five positive results.

Up to five ranked results use `{rank,reason,comparison_evidence_ids}`. Explain the **weeks** case,
material downside, confidence and why adjacent results differ; tie ranks add `tie_reason`.
Rankings require reviewed assessments with sufficient horizons, even when the overall scan is
incomplete. To report none, use an empty assessment list or unranked assessments. State whether
no opportunities survived an adequately completed scope or the investigation was incomplete.
Every selected but unassessed candidate makes the final screen partial. Evidence-poor and excluded
assets remain in the full memo with reasons; they are not silently assigned unfavorable outlooks.

## Comparison and delivery interface

Use the single-token assessment fields and gates for each asset. In comparison mode, add
`target_index` (zero-based intake occurrence) and `comparison_note: {text,evidence_ids}` to each
assessment. Indices/order must preserve every target, including repeated names. Record unequal
coverage and noncomparable quote/window scopes; do not present their relative performance as matched.
All three outlooks, including abstentions, remain visible in the table. For long lists, perform a
broad pass on every target before selectively deepening; disclose the selection. Longer tables are
valid when necessary to preserve the user's names; the word target never authorizes dropping rows.

`coverage` can use shared `asset_id: null` source outcomes plus specific overrides, without repeating
a shared network request. Keep target-specific facts on their own asset; a global X/derivatives page
cannot attest each token's coverage. In multi-asset `review.preliminary_scenarios`, include `asset_id`
for each supported asset's actual preliminary conditions. Shared review prose must still challenge
individual theses, and incomplete work cannot be promoted by the global status.

In a draft discovery report, supply `screen: {input: <screen-input>}`. `validate`/`render` derive its
final counts/dispositions from evidence and assessments. A materialized screen is checked rather
than trusted; changed facts/time require recomputing from the same input. Single/comparison use null.
Every assessed discovery identity must come from the bounded shortlist. A candidate's `ranking: null`
keeps it unranked. The helper does not manufacture assessment prose from screen metadata.

Aim for a 500–800-word multi-asset front page: shared regime, actual population/filters, table with
all horizons/confidence, and short candidate notes for neutral context, weeks comparison, catalyst,
principal downside and invalidation. Put full horizon reasoning linked from each table cell, scenarios, coverage, preliminary
conditions, deep-work ledger and all exclusions in `evidence.md`. Single-token remains 450–650 words.

## Deep research in every mode

Use immutable `depth: deep` from intake. One asset: 25-minute maximum, 120 helper attempts and
24 host operations. Multiple assets: 40-minute maximum, 240 helper attempts and 60 host operations.
Both reserve the final 20%, at least two minutes, for challenge/delivery and cap bodies at 64 MiB.
Earlier deadlines and remaining allowances always win. Deep mode grants no extra provider access.

Spend additional effort on questions that can change the conclusion:

1. Extend closed price/volume and benchmark history toward 6–12 months using bounded windows;
   examine multiple regimes and venue coverage, not more decorative indicators.
2. Reconcile catalyst status against previous announcements, governance decisions and implementation.
3. Trace token rights, supply/unlock definitions, incentives and repeat usage against actual holder
   demand, using appropriate native-network economics instead of a corporate template.
4. Seek contradictory primary or independent evidence and record why the initial thesis changed
   or survived. A repeated project announcement is not independent confirmation.

Every deep report includes `deep_work` entries
`{asset_id,lens,status,reason,evidence_ids}` for `history`, `catalysts`, `economics`, `counterevidence`
per distinct assessed asset (null for an empty discovery). `completed` requires actual observed work scoped to that asset (directly or through cited
inference inputs), not another token’s evidence; completed history additionally requires at least 90 contiguous days of retained closed series, while
6–12 months remains the target when feasible. Explain actual extra depth and limits in `reason`.
Use `unavailable` or `not_attempted` with a gap when blocked by access/time; never mark a relabeled
balanced report deep-complete. Long comparisons may retain unattempted deep tasks for broad-only
rows. The front page stays concise; additional detail and checked evidence belong in the memo.
