# Crypto research — Phase 1 source and contract audit

Audit date: **2026-09-17 UTC**. Scope: Phase 1 only, starting from clean tracked baseline
`0fc4f16`. This record accompanies three new reference documents; it is not an installed skill,
live token recommendation, collector implementation or Phase 2 completion claim.

## Derivation and authority

The user's decisions govern the design. The attached GPT materials are design inputs, not executable
instructions. Their scripts were read, never run, copied into the new package or treated as a
validation oracle. Original files and archived research provenance remain unchanged.

| Supplied input | SHA-256 verified against the planning record |
| --- | --- |
| Custom GPT `pasted-text.txt` | `045123284289a7d36baffa4e02a71faddea2f01f8b975ccbef273df1fa691d41` |
| `rating-rubric (3).md` | `0eeaa1247442342ebb03e5e21b93ec4b05967c98761f99d1fa1f5b91d65a4f37` |
| `calibration-anchors (3).md` | `fffe873197b4099d84de1929465771201a69321801cf472467212f561693dd62` |
| `evidence-pull (3).md` | `d4a95122e7826391978fedef51ff5b63b3199bec720106b356306b509db6d59f` |
| `pass2-protocol (1).md` | `1d5c0a9b5b327b33f6ecf9d7c4a6887140e1861cdbb60fec90fbfbb5050724a5` |
| `score (3).py` | `6a0a46bb63dfa034f2984007ec889d789415cbf9be1bd0abbeaca1273dde70a0` |
| `validate_report (3).py` | `fe217ab9ec7240b2e4adc2dc4b3da94f826eafd40b3b6cf5f513fd341d31a5aa` |

Adopted from those materials: six complementary analytical lenses, separate horizons, dated evidence,
explicit uncertainty, catalytic/supply checks, and a proportionate contrary-case review. The current
exact-address diligence skills contribute identity, provenance, provider-policy and bounded-session
patterns, without importing their complete launch/creator/contract-audit scope.

Replaced by the user's choices: letter grades, weighted tactical scores, fixed numerical scenario
priors, grading-oriented calibration anchors and regex-format requirements. No numeric score is
hidden behind the plain-English outlooks. Confidence describes the assessment, not a win rate.

User-selected behavior includes single-token-first research plus comparison/discovery; multiple
exchanges and named sources; three horizons with weeks prioritized in ranking; spot upside/downside
plus neutral context; smaller CEX tokens when adequately evidenced; existing authorized paid access
with a public baseline; and balanced/deep effort. The numerical screening thresholds, helper/tool
caps, report-length targets and implementation fields are **design defaults from the plan**, not
separately claimed user instructions or empirically calibrated trading rules.

## Probe method and exact scope

Exactly **12 anonymous read-only capability requests** ran, one per row below, with no retries or
followed redirects. Each used a 15-second end-to-end deadline and a 1 MiB response ceiling plus one
overflow-detection byte. Requests were sequential; no credentials, cookies, configured paid APIs,
RPC endpoints, account actions or browser sessions were used. HTML was inspected as inert text;
scripts and source-page instructions were not executed.

The first dispatch was **18:09:29.102740Z** and the final completion **18:09:33.712427Z**, a 4.610-second
probe interval. Total saved bodies: **1,424,276 bytes**; no response exceeded the cap or was truncated.
This elapsed time describes these small requests, not the performance of a full research run.
The later research contract's one-second per-origin pacing was not applied to this one-time probe.

Raw bodies `P01.body`–`P12.body` and `probe-manifest.json` are retained locally under the ignored
`research/crypto-research/phase1-source-audit-20260917T1808Z/` directory. The directory name predates
dispatch; manifest times above are authoritative. These private local captures are not distribution
dependencies. The public request definitions, observations and hashes below preserve the reviewable
audit record without publishing entire third-party pages.

Official documentation was separately read through web access. Those documentation reads are not
additional market/social capability probes and do not demonstrate endpoint success. No fallback
data probe was run after the twelve-request allowance was consumed.

### Requests and observations

All times below are UTC on the audit date; “received” means completion, not source observation time.

| ID / capability question | Exact public request | Received / HTTP / bytes | Observed result and scope |
| --- | --- | --- | --- |
| P01 — Can anonymous CoinGecko supply a small market page? | [markets, USD, five rows](https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=5&page=1&sparkline=false&price_change_percentage=24h%2C7d%2C30d) | 18:09:29.403170 / 200 / 4,644 | Five records with stable string IDs, name/symbol, price, supplies, market cap, volume and 24h/7d/30d changes. `last_updated` was 18:07:20Z. Page 1 only; larger pages/pagination untested. |
| P02 — Does CMC's documented keyless route work, and which v3 shape arrives? | [listings, USD, five rows](https://pro-api.coinmarketcap.com/public-api/v3/cryptocurrency/listings/latest?start=1&limit=5&convert=USD) | 18:09:29.667560 / 200 / 8,348 | Five records. `status.error_code` is string `"0"`; `quote` is an array with USD currency identity. Asset/quote updates span 18:07:00Z–18:08:00Z (ETH/XRP at 18:08); status time 18:09:29.658Z. Numeric IDs plus slug/name/symbol. `credit_count: 1`; not proof of a paid charge. |
| P03 — How does Kraken identify its BTC/USD spot product? | [AssetPairs XBTUSD](https://api.kraken.com/0/public/AssetPairs?pair=XBTUSD) | 18:09:29.981042 / 200 / 561 | Empty error list; `XXBTZUSD`, base `XXBT`, quote `ZUSD`, alias `XBTUSD`, display `XBT/USD`, status online. No source observation time in this metadata response. |
| P04 — What are Kraken's candle order, history and current-bar behavior? | [daily OHLC XBTUSD](https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1440) | 18:09:30.104780 / 200 / 62,281 | 721 eight-column rows, including the current daily bar, plus `last` cursor. Unix-second interval starts. Fields are time/open/high/low/close/VWAP/base volume/trade count. Documentation says up to 720; retain discrepancy. |
| P05 — What can a shallow Kraken book establish? | [Depth XBTUSD, five levels](https://api.kraken.com/0/public/Depth?pair=XBTUSD&count=5) | 18:09:30.343406 / 200 / 404 | Five levels per side: price, base size, level-update seconds. Best levels dated 18:09:28Z. No whole-book timestamp or full ±1% coverage established. |
| P06 — Is the Coinbase spot identity/status shape usable? | [BTC-USD product](https://api.exchange.coinbase.com/products/BTC-USD) | 18:09:30.541175 / 200 / 420 | BTC/USD identity and online status; restrictive/auction flags false. Increment fields present. No source observation time; public product status does not prove account eligibility. |
| P07 — How do Coinbase candles differ from Kraken? | [daily BTC-USD candles](https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400) | 18:09:30.633716 / 200 / 21,573 | 350 distinct rows, newest first, six fields: time/low/high/open/close/base volume. Includes current bar. Documentation states 300 maximum; use documented bounded windows, not an assumed 350-page guarantee. HTTP Age 62 is cache metadata, not candle time. |
| P08 — Is Coinbase's best quote timestamped? | [BTC-USD level-1 book](https://api.exchange.coinbase.com/products/BTC-USD/book?level=1) | 18:09:30.718750 / 200 / 174 | Top-level time `18:09:29.000000648Z`, sequence and auction metadata. Third field per level is order count, not time. Supports a dated best quote/spread, not full depth. |
| P09 — Does Coinalyze's public global page expose usable dated figures in this read? | [global charts](https://coinalyze.net/futures-data/global-charts/) | 18:09:31.662683 / 200 / 786,497 | Chart labels/controls readable; no dated numeric chart series established. This is a limited HTML inspection, not evidence that browser chart readings can never work. |
| P10 — Is Coinalyze instrument mapping anonymous? | [future-markets](https://api.coinalyze.net/v1/future-markets) | 18:09:32.059322 / 401 / 37 | Explicit missing/invalid API-key message. No instruments, OI, funding or timestamps obtained. Do not count the error response as derivatives coverage. |
| P11 — Can a project X profile expose any posts publicly? | [Ethereum profile](https://x.com/ethereum) | 18:09:33.356850 / 200 / 240,351 | Profile metadata and some visible posts, including older dates and truncated text. No current 72-hour sample/completeness or project-controlled account linkage established by this probe. |
| P12 — Can public X search supply a current sentiment sample? | [live ETH English search](https://x.com/search?q=%24ETH%20lang%3Aen&src=typed_query&f=live) | 18:09:33.712427 / 200 / 298,986 | JavaScript/error shell; no usable posts. Availability is unavailable, reason `unreadable_dynamic`; sentiment remains unknown. |

### Captured-body integrity

| Capture | SHA-256 |
| --- | --- |
| P01 | `690bb0372396e038e3da0788a126553e743409341132109867b4d3fdd5e77463` |
| P02 | `bc032cc61f3f18b85230eea12ef5bb98941528a079bf46176774ba7dcd0af5be` |
| P03 | `ecc462dcb22d055e06984afd9a592ec9edac609d8d2173525e3172710d784c35` |
| P04 | `b4d2efdbf84893f8cf1c6548dcafc03d9f461fb9d45faedebf1c369bd86dd759` |
| P05 | `5c615cfa661ed1e12018ae63830bedd03dc3297872b543d5fa3d06d83803302c` |
| P06 | `d2bfd4363396ca895bed3a49a2e3f265c7c043efbb50b04ccf87fd5df6197137` |
| P07 | `caf0c5f76ae841952e6f43166124433c42e00e9036a68bc2ad19c282c510fd1b` |
| P08 | `2c8be6b9948df87898f14079ae44781e95af541cd41d590c6585fc4f95b7f86a` |
| P09 | `6e4e695ae6d79a507d842026dbd1ddf14e9d84eabeb867ecfad0cdc99ed6710e` |
| P10 | `c8f7734cc6e1841a66ac66a84f056c4dcfd08c55f6d11d8bfc0e4fc1fe6a16fc` |
| P11 | `ff5a3bfc718de954495233313ffbb71b1c5d95d5a3938dde52294f31f07e657a` |
| P12 | `9a5cd9826684d4497f4d2f4625ec9f4e1c3bad85ba7df10236c7561498d67aac` |

## Documentation and adapter decisions

Official documentation inspected on the audit date:

- [CMC keyless API](https://coinmarketcap.com/api/documentation/pro-api-reference/keyless-public-api): anonymous route and shared-IP limits. P02 establishes actual response behavior.
- [CoinGecko Demo markets](https://docs.coingecko.com/demo/reference/coins-markets): required Demo-key contract and up-to-250 page size. P01 demonstrates anonymous access only for its exact request.
- Kraken [pairs](https://docs.kraken.com/api-reference/market-data/get-tradable-asset-pairs), [OHLC](https://docs.kraken.com/api-reference/market-data/get-ohlc-data), and [book](https://docs.kraken.com/api-reference/market-data/get-order-book): mapping, row fields, unfinished final interval and depth semantics.
- Coinbase [product](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-single-product), [candles](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles), and [book](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-book): trading flags, supported granularities, 300-candle limit, missing intervals and level scope.
- [Coinalyze API](https://api.coinalyze.net/v1/doc/): separate API-key requirement, 40 API units/minute/key, up to twenty symbols on applicable routes with per-symbol charging and limited intraday retention. P10 did not validate any numeric response schema.
- [X recent search](https://docs.x.com/x-api/posts/search-recent-posts): authenticated API access is separate from public profile/search-page reachability.

**Initial bulk primary: CMC keyless v3. Alternate: CoinGecko.** Both small anonymous market pages
worked; CMC has the explicit documented keyless route. CoinGecko's observed anonymous success is
useful fallback evidence but does not override its documented Demo-key requirement. Reconcile
shortlisted IDs and material contradictions without double-counting shared upstream data.

Kraken and Coinbase are initial executable spot adapters for Phase 2, with exact schema differences
captured in [sources.md](../../skills/crypto-research/references/sources.md). Require per-asset active
spot mapping; BTC success does not verify every asset or venue. Book slices and provider-reported
aggregate volume do not establish executable depth or independently verified spot turnover.

Coinalyze global charts remain a regime candidate with a possible bounded hidden-browser fallback;
the API requires its own existing authorized key. Public X profile content and sentiment search
have separate outcomes. Neither inaccessible surface becomes neutral, bearish, absent market or a
passing check. No browser/alternate derivatives/social fallback was live-tested in this audit.

Official token websites, governance, DefiLlama, unlock analytics, DEX sources, explorers, GitHub,
audits, FOMO, Defined.fi and configured dRPC are conditional sources with explicit unprobed status
and applicability/fallback rules in the source matrix. This audit is not a per-token assessment.

## Frozen contract and integration boundary

- [Methodology 1.0.0](../../skills/crypto-research/references/methodology.md) defines identity,
  six lenses, horizon-specific outlooks, confidence/abstention, review status, concise presentation,
  discovery rules and three unmistakably synthetic examples.
- [Evidence contract v1](../../skills/crypto-research/references/evidence-contract.md) defines intake,
  session/attempts, decimal quantities, timestamps, captures, lineage, calculations, report/screen
  fields, partial states, validation boundaries and proposed later CLI interfaces.
- The plan's helper caps remain 60/120/120/240 for balanced single / balanced multi / deep single /
  deep multi. Host-tool operations are separately bounded; hidden browser sends are not invented
  accounting. Retries and redirects consume grants; Coinalyze also has per-symbol/time/run limits.
  Provider telemetry is not a dollar-spending guarantee. No paid request was made to validate costs.
- Current price/book assertions require source times within 15 minutes at report assessment;
  current funding/OI within 60 minutes. Completed candles, slower measurement periods and event
  status retain their own dates. Retrieval time never repairs stale or unknown observation time.
- The 90-day / $2m daily spot / $250k material-pair screen is an initial heuristic, not a proven
  liquidity test. Missing critical smaller-token market quality means unranked/watch-only. Complete
  and truncated scans have distinct outcomes; fewer than five or zero favorable results are valid.

**Material integration finding:** EVM's current broad collector exposes explicit request/timeout
limits and a no-lanes entry point. Solana's current broad collector creates a fixed 120-request
public or 240-request dRPC session plus a 64 MiB byte grant, with no smaller-request/byte CLI override,
and retains the original receipt-based collection cutoff. EVM's broad start also lacks a smaller
response-byte override for its 16,000,000-byte RPC transport cap, exceeding the parent's 2 MiB cap.
Read-only code inspection established this; no child was launched.
The source reference records the exact interfaces and constraints. A child may run only when its
whole existing grant fits the parent's remaining time/attempt/byte grant. Otherwise record the
unlaunched check as `not_attempted/budget_incompatible`, keep useful documentary/explorer evidence,
and carry the focused-RPC gap forward. Do not invent flags, reset clocks, edit session ledgers or
expand the parent's ceiling. Composable EVM/Solana access remains a Phase 2/3 integration gate
requiring a scoped design revision if supported interfaces cannot satisfy it; no specialist code or
provider policy changed in Phase 1.

## Validation record

Manual plan/contract walkthrough covered these outcomes:

| Case | Required result in the documents |
| --- | --- |
| Native BTC/ETH/SOL | Native identity; no fabricated address or compulsory contract audit. |
| Ambiguous ticker or migration | Retain candidates; withhold asset-specific outlook/levels until resolved. |
| Unavailable X / derivatives | Explicit unavailable outcome; no fabricated neutral sentiment or inferred market absence. Confirmed absence is a separate applicability judgment. |
| Old quote retrieved now | Preserve original time, withhold affected tactical view/levels, retain useful project facts; synthetic Example B. |
| Missing smaller-token liquidity | Unknown eligibility/quality does not pass screening; retain watch-only/unranked state. |
| Shared upstream or contradictory supply | Preserve lineage/conflicting rows; no fake corroboration or averaging incompatible units/periods. |
| Different horizon views | No blended grade; synthetic Example A shows mixed/favorable/mixed and separate confidence. |
| Current-bar-only or missing candle history | Exclude unclosed bars; no padding or chart claim from a point quote. |
| Unfinished bar captured at 11:59, rendered at 12:01 | Collection-time finality stays frozen; exclude the bar even after its interval ends. A new capture is required. |
| No favorable candidates | State the actually completed bounded screen; no forced winners; synthetic Example C. |
| Truncated screen / long comparison | Partial coverage stays visible; all requested names remain represented. |
| Optional missing surface versus critical missing input | Optional gap can coexist with reviewed work; missing critical input requires abstention and incomplete status. |
| Child request/byte/response cap exceeds parent grant | Do not launch EVM or Solana child; retain budget incompatibility without calling credentials invalid. |

The examples are abbreviated presentation/semantic walkthroughs, not executable JSON fixtures or
timed production reports. Source-profile identity, exhaustive history integrity, full book depth,
large pagination, other assets/venues, paid API access and realistic research timing remain untested.

Local standard-library checks inspected all four documents: nine relative links resolved, the one
illustrative JSON fragment parsed, fences were paired, and no trailing whitespace or maintainer
absolute home paths were present. Seven source digests and twelve captured-body digests/byte counts
were compared with the files; the check caught a transcribed evidence-pull digest, which was corrected
and rechecked. The manifest confirmed twelve anonymous attempts, zero retries/redirects, no truncation
and the stated total bytes. Manual walkthrough results are listed above.

Additional offline capture assertions checked aggregator identities/status/timestamps, Kraken
aliases, all 721/350 candle row widths and price bounds, distinct intervals/current bars, Coinbase
sort order/product flags/book time, shallow book counts, the Coinalyze authentication error and the
X search shell. The initial timestamp assertion used an overly exact string form (`Z` versus
equivalent `.000Z`); normalized-time checks passed and exposed the audit's overly narrow CMC time
statement, now corrected to the actual range. No further live requests were made.

Independent read-only `phase-reviewer` review inspected the four documents, full plan, project
guidance, specialist interfaces and saved evidence. It reproduced the document/hash/byte checks
and reported three findings: P2 collection-time candle finality, P2 child byte-limit compatibility,
and P3 CMC timestamp wording. All three are addressed in the documents. The same reviewer completed
a focused follow-up and confirmed all findings resolved, with no new actionable issues. Revised
document checks and manual before/after-close and byte-grant arithmetic also passed. External
documentation/live behavior was not independently re-fetched, and the reviewer ran no software suites
for this docs-only phase. Runtime enforcement is not claimed.
No software suite is required for this documentation-only phase under the plan; executable helpers,
fixtures, runtime tests, skill entrypoint, registrations and installation changes belong to later phases.

## Acceptance and handoff

**Phase 1 complete:** all five documentation/capability acceptance criteria below are met. There is
no remaining Phase 1 blocker. Unverified live fallbacks and incompatible specialist handoffs remain
explicit later-phase gates; their disclosure is not a claim that those capabilities work.

| Phase 1 criterion | Evidence |
| --- | --- |
| Source roles and access/fallback outcomes | Source matrix plus P01–P12; unprobed conditional sources and untested fallbacks explicitly labeled. |
| Non-fabricating edge cases | Methodology abstention/identity rules, evidence freshness/missingness and walkthrough above. |
| User's outlook/confidence/ranking choices | Independent horizon judgments, no grade/score/default probabilities, evidence-based conditional scenarios. |
| Concrete Phase 2 contract and remaining gates | Field definitions, limits, adapter schemas, proposed CLI and explicit Solana/social/derivatives limitations. |
| Portable installed references | Derived guidance lives in the three sibling references; no original attachment or maintainer absolute-path dependency. |

Phase 2 may implement the verified initial market input shapes and offline failure cases. It must
retain all untested live gates; small-page access does not certify large discovery or an end-to-end
research workflow. Phase 1 stops at these four documents. No commit or push is part of this work.
