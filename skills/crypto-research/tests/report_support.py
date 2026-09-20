"""Synthetic run builder shared by report and workflow tests; all network access is mocked."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import market_data as m
import report as r

FIX = m.read_file(Path(__file__).parent / "fixtures/complete-research.json")
RAW = m.read_file(Path(__file__).parent / "fixtures/research-sources.json")
AS_OF = RAW["as_of"]
NOW = float(m.epoch(AS_OF))


def packet(payload):
    return {"body": m.encoded(payload), "status": 200, "headers": {}, "truncated": False}


def make_run(path, variant="protocol", intake=None, history_days=90):
    symbol, pid, name = {"protocol": ("ATL", "atlas-example", "Atlas Example"),
                         "btc": ("BTC", "bitcoin", "Bitcoin"), "sol": ("SOL", "solana", "Solana")}[variant]
    m.init_run(path, {"request": f"Research {symbol}, including token value capture and downside. https://project.invalid/docs",
                     "targets": [{"input": symbol}], "requested_urls": [{"url": RAW["project"]["url"], "purpose": "supplied project docs"}],
                     "constraints": {"synthetic": True}, **(intake or {})}, NOW)
    with m.Run(path, clock=lambda: NOW, sleeper=lambda _: None) as run:
        payload = deepcopy(FIX["coingecko"])
        payload[0].update(id=pid, symbol=symbol.lower(), name=name)
        m.fetch(run, {"source_id": "coingecko", "operation": "markets", "parameters": {"ids": [pid]}}, True,
                transport=lambda *_: packet(payload))
        aid = "coingecko:" + pid
        product = deepcopy(FIX["coinbase_product"]); product.update(id=symbol+"-USD", base_currency=symbol)
        req = {"source_id": "coinbase", "operation": "identity", "asset_ids": [aid],
               "parameters": {"product_id": product["id"], "base": symbol, "quote": "USD"}}
        m.fetch(run, req, True, transport=lambda *_: packet(product))
        iid = run.evidence["instruments"][0]["id"]
        m.fetch(run, {"source_id": "coinbase", "operation": "ohlcv", "asset_ids": [aid], "instrument_id": iid,
                     "parameters": {"start": "2026-09-17T09:00:00Z", "end": "2026-09-17T12:00:00Z", "interval_seconds": 3600}},
                True, transport=lambda *_: packet(FIX["coinbase_candles"]))
        m.fetch(run, {"source_id": "coinbase", "operation": "book", "asset_ids": [aid], "instrument_id": iid,
                     "parameters": {"level": 2}}, True, transport=lambda *_: packet(FIX["coinbase_book"]))
        # Separate long history supports week/month judgments; three hourly bars cannot do that.
        day = int(NOW)//86400*86400
        daily = []
        for n in range(history_days+1):
            close = m.number('14.10') + m.number(str(n)) / 100
            daily.append([day-(history_days-n)*86400, str(close-m.number('0.1')), str(close+m.number('0.1')),
                          str(close), str(close), '70000'])
        m.fetch(run, {"source_id": "coinbase", "operation": "ohlcv", "asset_ids": [aid], "instrument_id": iid,
                     "parameters": {"start": m.stamp(day-history_days*86400), "end": m.stamp(day+86400), "interval_seconds": 86400}},
                True, transport=lambda *_: packet(daily))
        # Mocked HTTP captures are explicitly relabeled so no fixture can be mistaken for a live pass.
        for c in run.evidence["captures"]:
            c.update(transport="synthetic", upstream_ids=[c["source_id"] + "-fixture"],
                     metadata={**c["metadata"], "extraction_basis": "synthetic fixture"})
        run.save()
        captures, rows = [], []
        material = {**RAW, **FIX['additional_sources']}
        for key in ("project", "economics", "catalyst", "regime", "official_x", "public_sentiment", "coinalyze", "derivatives", "supply", "adoption", "liquidity", "positioning"):
            data = material[key]; cid = "capture-" + key
            captures.append({"id": cid, "source_id": key, "url": data["url"], "retrieved_at": AS_OF,
                             "outcome": "unusable" if "outcome" in data else "usable", "transport": "synthetic",
                             "excerpt": data["excerpt"], "upstream_ids": ["project-announcements" if key in ("project", "economics", "catalyst", "official_x", "supply") else key],
                             "metadata": {"role": "official_website" if key == "project" else key}})
            if "outcome" in data:
                e = m.gap("No usable " + key.replace("_", " ") + " observations; the source outcome establishes no market direction.", data["outcome"], [aid], captures=[cid])
            else:
                e = m.observation(data["excerpt"], cid, [] if key == "regime" else [aid])
                e["claim_type"] = "source_claim"
            e["id"] = "e-" + key; rows.append(e)
        for key, why in (("onchain", "budget_incompatible"), ("coinmarketcap", "not_needed")):
            e = m.gap("Focused RPC grant is incompatible with the remaining parent limits." if key == "onchain" else "CoinGecko supplied the primary listing; no unresolved aggregator fact justified an alternate.", why, [aid], attempted=False)
            e["id"] = "e-" + key; rows.append(e)
        r.record(run, {"captures": captures, "evidence": rows})
        ids = {"price": next(e["id"] for e in run.evidence["evidence"] if e["metric"] and e["metric"]["name"] == "spot_price"),
               "series": next(e["id"] for e in run.evidence["evidence"] if e["metadata"].get("kind") == "ohlcv"),
               "book": next(e["id"] for e in run.evidence["evidence"] if e["metadata"].get("kind") == "book"),
               "identity": run.evidence["instruments"][0]["status_evidence_ids"][0]}
        ids['daily'] = next(e['id'] for e in run.evidence['evidence'] if e['metadata'].get('interval_seconds') == 86400)
        ids["return"] = m.calculate(run, {"operation": "return", "evidence_ids": [ids["series"]],
                                        "start": "2026-09-17T10:00:00Z", "end": "2026-09-17T12:00:00Z"})["evidence_id"]
        report = make_report(run, aid, iid, ids, variant)
    return report, ids


def c(sentence, *ids, levels=False):
    return {"text": sentence, "evidence_ids": list(ids), **({"levels": []} if levels else {})}


def make_report(run, aid, iid, ids, variant):
    scenario = {"horizons": list(r.HORIZONS),
                "bull": c("Spot participation broadens and the governance discussion creates a credible path toward durable token demand. That would strengthen the weeks thesis; an announcement alone would not establish delivered benefits.", "e-catalyst", ids["series"], levels=True),
                "base": c("Activity continues but operator incentives remain the main growth mechanism. Price can consolidate while token-holder benefits remain indirect, leaving the longer horizon dependent on implementation rather than enthusiasm.", "e-economics", levels=True),
                "bear": c("Demand fades as incentives normalize, while operators retain the economic benefit. Weakening spot structure would remove the principal short-term support and expose the gap between network usage and holder economics.", "e-economics", ids["series"], levels=True)}
    critical = {key: {"status": "adequate", "reason": "Applicable observed evidence supports this bounded input.", "evidence_ids": [eid]}
                for key, eid in {"identity": "e-project", "price": ids["price"], "structure": ids["series"], "market_quality": ids["book"],
                                 "benchmark": "e-regime", "catalysts": "e-catalyst", "additional_lens": "e-economics"}.items()}
    critical['market_quality'].update(reason='Captured band plus confirmed spot turnover; concentration remains a risk.', evidence_ids=[ids['book'], 'e-liquidity'])
    critical['additional_lens'].update(reason='Primary supply schedule, quantified adoption and positioning.', evidence_ids=['e-supply','e-adoption','e-positioning'])
    judgments = [("mixed", "Completed spot bars improved, but near-term participation and single-venue positioning leave the immediate balance uncertain."),
                 ("favorable", "Spot improvement and a dated governance discussion support a conditional weeks case, provided participation persists beyond the announcement."),
                 ("unfavorable", "Scheduled issuance and fewer paying repeat users weigh on the months case despite rising subsidized transactions.")]
    horizons = {h: {"outlook": outlook, "confidence": "medium", "rationale": why, "evidence_ids": [ids["daily"], "e-adoption", "e-supply", "e-catalyst"],
                   "critical_input_status": deepcopy(critical),
                   "invalidation": c("Reassess if completed spot structure deteriorates or documented token rights materially change.", ids["series"], "e-economics", levels=True)}
                for h, (outlook, why) in zip(r.HORIZONS, judgments)}
    for hid in ('1-3W','1-3M'): horizons[hid]['critical_input_status']['structure']['evidence_ids'] = [ids['daily']]
    gaps = [c("Public X posts and global derivatives observations were unavailable. The observed perpetual is one venue only; official announcements establish the project's narrative, not independent public sentiment.", "e-public_sentiment", "e-coinalyze", "e-positioning"),
            c("The book is a snapshot concentrated on one venue; no future execution guarantee or broad contract audit follows.", ids["book"], "e-liquidity", "e-onchain")]
    coverage_map = {"coinmarketcap": "e-coinmarketcap", "coingecko": ids["price"], "spot": ids["book"], "regime": "e-regime",
                    "coinalyze": "e-coinalyze", "derivatives": "e-positioning", "official_website": "e-project", "official_x": "e-official_x",
                    "public_sentiment": "e-public_sentiment", "token_economics": "e-economics", "catalysts": "e-catalyst", "onchain": "e-onchain"}
    coverage = [{"surface": surface, "asset_id": aid, "required": False, "availability": m.lookup(run.evidence["evidence"], eid)["availability"],
                 "reason": "Bounded fixture source outcome; see retained source material and scope.", "evidence_ids": [eid]} for surface, eid in coverage_map.items()]
    result = {"schema_version": m.SCHEMA, "methodology_version": "1.0.0", "run_id": run.intake["run_id"], "as_of": AS_OF,
              "mode": "single", "depth": "balanced", "research_status": "reviewed", "screen": None, "evidence_path": "evidence.json",
              "summary": c("The weeks setup is conditionally favorable, while weak direct value capture limits the longer case. Evidence supports a differentiated outlook, not a guarantee that improved trading activity will persist.", ids["series"], "e-economics"),
              "regime": {"summary": "The narrow BTC/ETH fixture snapshot supports risk appetite, but does not establish market-wide breadth or a durable macro trend.", "evidence_ids": ["e-regime"], "limitations": ["Coinalyze charts supplied no dated numerical observations."]},
              "coverage": coverage,
              "assessments": [{"asset_id": aid, "identity": {"target_input": run.intake["targets"][0]["input"], "status": "verified", "rationale": "Provider identity and selected spot market match the supplied project context.", "evidence_ids": [ids["identity"], "e-project"]},
                               "primary_market": {"instrument_id": iid, "evidence_ids": [ids["price"], ids["identity"]]},
                               "neutral_takeaways": [c("Atlas provides a fictional settlement service. Its token pays charges and participates in governance, while operating activity should be distinguished from returns to passive holders.", "e-project"),
                                                     c("Service operators receive the documented fees; holders have no automatic equity, redemption or distribution right. Incentives may explain some usage growth, so adoption is not equivalent to durable token demand.", "e-economics")],
                               "horizons": horizons, "scenarios": [scenario], "catalysts": [{"name": "Operator-incentive governance discussion", "event_start": "2026-09-20T12:00:00Z", "event_end": "2026-09-20T13:00:00Z", "timezone": "UTC", "status": "scheduled", "checked_at": AS_OF, "evidence_ids": ["e-catalyst"]}],
                               "risks": [c("A discussion is not a binding vote or deployed change. Expectations can reverse if participants mistake an agenda for committed holder benefits.", "e-catalyst")],
                               "gaps": gaps, "ranking": None, "review_status": "reviewed"}],
              "review": {"status": "complete", "strongest_bear_case": c("Protocol usage can rise without creating sufficient holder demand; the strongest adverse explanation is incentive-supported activity whose economics accrue elsewhere.", "e-economics"),
                         "checks": [{"claim": "Checked holder rights and whether the catalyst is a binding vote.", "outcome": "checked", "evidence_ids": ["e-economics", "e-catalyst"]},
                                    {"claim": "Could not test leverage crowding or public sentiment.", "outcome": "unavailable", "evidence_ids": ["e-derivatives", "e-public_sentiment"]}],
                         "revisions": [], "unresolved_evidence_ids": [], "preliminary_scenarios": [deepcopy(scenario)]}}
    result['assessments'][0]['catalysts'].append({'name':'Scheduled issuance of 2,000 transferable ATL', 'event_start':'2026-11-01T00:00:00Z', 'event_end':'2026-11-01T00:00:00Z', 'timezone':'UTC', 'status':'scheduled', 'checked_at':AS_OF, 'evidence_ids':['e-supply']})
    result['review']['checks'][0] = {'claim':'Checked primary supply schedule, paid usage, rights and catalyst status.', 'outcome':'checked', 'evidence_ids':['e-supply','e-adoption','e-economics','e-catalyst']}
    if variant != "protocol":
        a = result["assessments"][0]
        a["neutral_takeaways"][0] = c("This synthetic native-network case concerns transaction fees and security incentives. It does not require a token contract, and the fixture establishes no corporate ownership rights.", "e-project")
    return result


def partial(report, ids, identity=False):
    report = deepcopy(report); a = report["assessments"][0]
    report["research_status"] = a["review_status"] = "incomplete"
    report["summary"] = c("Background facts remain useful, but unresolved identity or an out-of-date price at assessment prevents a directional assessment. No price targets or neutral sentiment result are inferred from inaccessible sources.", ids["price"], "e-public_sentiment")
    if identity: a["identity"]["status"] = "ambiguous"
    for h in a["horizons"].values():
        h.update(outlook="insufficient_evidence", confidence=None, rationale="Critical evidence cannot support this horizon; this is not an adverse asset judgment.")
        h["critical_input_status"]["identity" if identity else "price"].update(status="missing", reason="Target is ambiguous." if identity else "Current price is unavailable or stale.")
        h["invalidation"] = c("Resolve the target and refresh current market observations before reassessing.", ids["price"], levels=True)
    a["gaps"].insert(0, c("The target remains ambiguous." if identity else "The retained quote does not satisfy the current-price requirement at the later assessment time.", ids["price"]))
    a["scenarios"] = []; a["primary_market"] = None
    report["review"]["status"] = "partial"
    return report
