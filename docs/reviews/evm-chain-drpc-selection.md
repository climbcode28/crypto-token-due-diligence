# Chain-specific dRPC selection — 2026-09-20

Implemented automatic endpoint selection for Ethereum (1), BSC (56), Base (8453) and Robinhood (4663). Explicit endpoint-variable overrides and credential-free public mode remain available. Missing endpoints never implicitly borrow another chain's export. Shared dRPC header authentication, live chain validation and finite budgets are unchanged.

Backend 3.9.3; workflow 3.6.3; reporting engine and schemas unchanged. Canonical EVM scripts/tests and documentation were mirrored to Claude with the documented port differences retained. Personal registrations and the private env file were not modified. Ignored HANDOFF.local.md now records the expanded network mapping.

## Verification

- Canonical EVM suite: 475 tests passed.
- Claude EVM suite: 475 tests passed.
- Repository integration suite: 4 tests passed.
- Independent read-only phase review: no actionable findings; reviewer separately ran 11 public-RPC and 27 optional-RPC tests.
- git diff --check: passed.
- Mirror comparison: only documented port differences.
- Sourced offline availability: configured/ready for all four chains; no network calls and no endpoint/key values printed.
- Live Ethereum IMD rerun: verified chain 1, deployed source match and fresh pin at block 26020435. Base/BSC live reachability is not claimed by these offline checks. The fresh broad report finalized and delivered successfully at research/imd-drpc-20260920/report/report.md, retaining its per-surface evidence limits.

The initial full run exposed six fixture failures because synthetic chain 31337 had relied on implicit Robinhood configuration; fixtures now select an explicit override, and offline CLI checks specify their chain. Passing checks above are after that correction. Fixture HTTPError ResourceWarnings remained non-failing.

## Changed files

Within both canonical `skills/crypto-evm-token-due-diligence/` and mirrored `.claude/skills/crypto-evm-token-due-diligence/`:

- SKILL.md
- scripts/rpc_collect.py, scripts/broad_collect.py, scripts/backend_common.py
- tests/test_public_rpc.py, tests/test_optional_rpc.py
- references/runbook.md, references/deterministic-backend.md
- assets/backend-release.json, assets/workflow-release.json

Also changed: mirrored CLAUDE-CODE-PORT.md, README.md, docs/provider-setup.md, env.example, this review record; local plan plans/evm-chain-drpc-selection.md and ignored HANDOFF.local.md. Research artifacts live under ignored research/imd-drpc-20260920/. Concurrent edits under skills/crypto-research were preserved and are outside this change.

Suggested commit: `Support chain-specific Ethereum, Base and BSC dRPC endpoints`. No commit or push performed.
