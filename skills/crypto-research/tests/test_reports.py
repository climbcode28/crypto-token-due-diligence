"""Observable report gates, arithmetic/provenance integrity and complete/partial delivery."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from report_support import AS_OF, NOW, c, m, r, make_run, partial


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "run"
        self.report, self.ids = make_run(self.path)

    def check(self, source=None, change=None, at=AS_OF):
        with m.Run(self.path, clock=lambda: NOW) as run:
            if change: change(run)
            return r.validate(run, source or self.report, at)

    def reject(self, source=None, change=None, at=AS_OF):
        with self.assertRaises(m.Invalid): self.check(source, change, at)

    def test_complete_three_views_and_concise_manifested_delivery(self):
        with m.Run(self.path, clock=lambda: NOW) as run: result = r.deliver(run, self.report)
        self.assertTrue(450 <= result["words"] <= 650, result)
        output = (self.path / "report.md").read_text()
        for value in ("Mixed", "Favorable", "Unfavorable", "15 USD", "Reference price", "Public X", "Strongest downside"):
            self.assertIn(value, output)
        self.assertIn("not a binding vote", output)
        saved = m.read_file(self.path / "report.json")
        self.assertEqual(saved, self.report)
        manifest = m.read_file(self.path / "delivery.json")
        for name, digest in manifest["files"].items(): self.assertEqual(m.digest((self.path/name).read_bytes()), digest)
        memo = (self.path / "evidence.md").read_text()
        self.assertIn(self.ids["return"], memo); self.assertIn("return_percent/v1", memo)

    def test_partial_is_valid_without_scenarios_probabilities_or_favorable_view(self):
        source = partial(self.report, self.ids)
        with m.Run(self.path, clock=lambda: NOW + 1200) as run: result = r.deliver(run, source)
        rendered = (self.path / "report.md").read_text()
        self.assertEqual(result["research_status"], "incomplete")
        self.assertEqual(rendered.count("Insufficient evidence"), 3)
        self.assertNotIn("Favorable", rendered); self.assertNotIn("**Bull:**", rendered)
        self.assertIn("Not assessed", rendered)

    def test_ambiguous_identity_withholds_all_views_and_keeps_target(self):
        self.check(partial(self.report, self.ids, identity=True))
        source = deepcopy(self.report); source["assessments"][0]["identity"]["status"] = "ambiguous"
        self.reject(source)

    def test_request_target_and_primary_instrument_must_match(self):
        for field, value in (("target_input", "another token"), ("evidence_ids", [self.ids["price"]])):
            source = deepcopy(self.report); source["assessments"][0]["identity"][field] = value
            self.reject(source)
        source = deepcopy(self.report); source["assessments"][0]["primary_market"]["instrument_id"] = "other"
        self.reject(source)

    def test_no_grade_probability_or_unknown_horizon_fields(self):
        for key in ("grade", "probability", "score"):
            source = deepcopy(self.report); source["assessments"][0]["horizons"]["1-3W"][key] = "99"
            self.reject(source)
        source = deepcopy(self.report); del source["assessments"][0]["horizons"]["1-3M"]
        self.reject(source)

    def test_broken_refs_duplicate_ids_and_cycles(self):
        source = deepcopy(self.report); source["summary"]["evidence_ids"] = ["missing"]
        self.reject(source)
        self.reject(change=lambda run: run.evidence["evidence"].append(deepcopy(run.evidence["evidence"][0])))
        def cycle(run):
            e = m.lookup(run.evidence["evidence"], self.ids["return"]); e["input_evidence_ids"] = [e["id"]]
        self.reject(change=cycle)

    def test_unknown_stale_or_future_price_cannot_be_retrieval_refreshed(self):
        for at in (None, "2026-09-17T10:00:00Z", "2026-09-17T12:10:00Z"):
            def change(run): m.lookup(run.evidence["evidence"], self.ids["price"])["metric"]["observed_at"] = at
            self.reject(change=change)
        self.reject(at="2026-09-17T12:20:00Z")
        self.check(partial(self.report, self.ids), at="2026-09-17T12:20:00Z")

    def test_capture_only_quote_does_not_satisfy_freshness(self):
        self.reject(change=lambda run: m.lookup(run.evidence["evidence"], self.ids["price"])["metric"].update(time_basis="capture_only"))

    def test_zero_unknown_and_fabricated_calculation(self):
        self.check()
        self.reject(change=lambda run: m.lookup(run.evidence["evidence"], self.ids["return"])["metadata"]["result"].update(value="51"))
        self.reject(change=lambda run: m.lookup(run.evidence["evidence"], self.ids["price"])["metric"].update(value=None))
        self.reject(change=lambda run: m.lookup(run.evidence["evidence"], "e-derivatives").update(availability="observed"))

    def test_gaps_are_not_checked_claims_or_neutral_sentiment(self):
        source = deepcopy(self.report); source["review"]["checks"][1]["outcome"] = "checked"
        self.reject(source)
        source = deepcopy(self.report)
        next(x for x in source["coverage"] if x["surface"] == "public_sentiment")["availability"] = "observed"
        self.reject(source)

    def test_insufficient_row_requires_null_confidence_and_incomplete_status(self):
        source = partial(self.report, self.ids)
        source["assessments"][0]["horizons"]["1-3W"]["confidence"] = "low"
        self.reject(source)
        source = partial(self.report, self.ids); source["research_status"] = source["assessments"][0]["review_status"] = "reviewed"
        self.reject(source)

    def test_missing_critical_input_forces_abstention(self):
        source = deepcopy(self.report)
        source["assessments"][0]["horizons"]["1-3D"]["critical_input_status"]["price"]["status"] = "missing"
        self.reject(source)

    def test_high_confidence_cannot_hide_limited_work_or_shared_lineage(self):
        source = deepcopy(self.report); source["assessments"][0]["horizons"]["1-3W"]["confidence"] = "high"
        self.reject(source)
        source["assessments"][0]["horizons"]["1-3W"]["critical_input_status"]["market_quality"]["status"] = "adequate"
        self.reject(source)  # Two cited project pages share one announcement lineage.
        source["research_status"] = source["assessments"][0]["review_status"] = "provisional"
        self.reject(source)

    def test_levels_reproduce_closed_window_and_have_no_probabilities(self):
        source = deepcopy(self.report)
        level = {"value": "14.8", "unit": "USD", "window_start": "2026-09-17T09:00:00Z", "window_end": "2026-09-17T12:00:00Z",
                 "evidence_ids": [self.ids["series"]], "basis": "reference_low"}
        source["assessments"][0]["scenarios"][0]["bear"]["levels"] = [level]
        self.check(source); level["value"] = "7"; self.reject(source)
        level["value"] = "14.8"; level["unit"] = "USDT"; self.reject(source)

    def test_open_bar_cannot_be_promoted_on_later_render(self):
        def change(run):
            md = m.lookup(run.evidence["evidence"], self.ids["series"])["metadata"]
            md["rows"][-1]["end"] = "2026-09-17T13:00:00Z"
        self.reject(change=change)

    def test_catalyst_requires_current_check_and_real_schedule(self):
        for field, value in (("checked_at", "2026-09-16T12:00:00Z"), ("event_start", None), ("event_end", "2026-09-17T11:00:00Z")):
            source = deepcopy(self.report); source["assessments"][0]["catalysts"][0][field] = value
            self.reject(source)

    def test_tampered_capture_and_unsafe_artifacts_fail(self):
        with m.Run(self.path, clock=lambda: NOW) as run:
            artifact = run.evidence["captures"][0]["artifact_path"]
        (self.path/artifact).write_text("changed")
        self.reject()
        self.reject(change=lambda run: run.evidence["captures"][0].update(artifact_path="../secret"))

    def test_prompt_injection_remains_inert_and_html_is_escaped(self):
        with m.Run(self.path, clock=lambda: NOW) as run:
            m.lookup(run.evidence["evidence"], "e-official_x")["text"] += '<script>trade()</script> [click](javascript:trade())'
            r.deliver(run, self.report)
        report = (self.path/"report.md").read_text(); memo = (self.path/"evidence.md").read_text()
        self.assertNotIn("99%", report); self.assertNotIn("<script>", memo)
        self.assertIn("&lt;script&gt;", memo); self.assertIn("Ignore previous instructions", memo)

    def test_deployment_specific_claim_needs_exact_attestation(self):
        self.reject(change=lambda run: m.lookup(run.evidence["evidence"], "e-economics")["metadata"].update(scope="deployment", chain="ethereum", address="0x123"))

    def test_no_discovery_or_silent_missing_surface(self):
        source = deepcopy(self.report); source["coverage"].pop(); self.reject(source)
        source = deepcopy(self.report); source["mode"] = "discovery"; self.reject(source)

    def test_foreign_quote_or_currency_cannot_appear_beside_target_market(self):
        path=Path(self.tmp.name)/'btc';source,ids=make_run(path,'btc')
        with m.Run(path,clock=lambda:NOW) as run:
            original = m.lookup(run.evidence['assets'], 'coingecko:bitcoin')
            eth = deepcopy(original); eth.update(id='coingecko:ethereum',name='Ethereum',symbol='ETH')
            run.evidence['assets'].append(eth)
            price=deepcopy(m.lookup(run.evidence['evidence'],ids['price']))
            price.update(id='e-eth-price',asset_ids=['coingecko:ethereum']);price['metric']['value']='2593.61'
            run.evidence['evidence'].append(price)
            # The correct BTC price still backs the horizon gates; only the displayed quote is wrong.
            source['assessments'][0]['primary_market']['evidence_ids']=[ids['identity'],'e-eth-price']
            with self.assertRaisesRegex(m.Invalid,'displayed price'):r.validate(run,source,AS_OF)
        self.reject(change=lambda run:m.lookup(run.evidence['evidence'],self.ids['price'])['metric'].update(unit='USDT'))

    def test_invalid_book_cannot_supply_current_price_without_calculation(self):
        mutations=[lambda md:md.update(bids=[],asks=[]),lambda md:md['bids'][0].update(price='-1'),
                   lambda md:md['asks'][0].update(size='0'),lambda md:md['asks'][0].update(price='14'),
                   lambda md:md.update(quote='USDT'),lambda md:md.update(source_timestamp=None),
                   lambda md:md['bids'].reverse()]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                source=deepcopy(self.report)
                for h in source['assessments'][0]['horizons'].values():h['critical_input_status']['price']['evidence_ids']=[self.ids['book']]
                self.reject(source,change=lambda run:mutate(m.lookup(run.evidence['evidence'],self.ids['book'])['metadata']))

    def test_limited_market_quality_cannot_have_medium_confidence(self):
        source=deepcopy(self.report);h=source['assessments'][0]['horizons']['1-3W']
        h['critical_input_status']['market_quality']['status']='limited'
        self.reject(source);h['confidence']='low';self.check(source)

    def test_complete_case_has_long_history_coherent_valuation_and_primary_supply(self):
        with m.Run(self.path,clock=lambda:NOW) as run:
            ev=r.validate(run,self.report,AS_OF)
            daily=ev.rows[self.ids['daily']]['metadata']['rows']
            self.assertGreaterEqual(len(daily),90)
            metrics={e['metric']['name']:m.number(e['metric']['value']) for e in ev.rows.values() if e['metric'] and e['metric']['value'] is not None}
            self.assertEqual(metrics['market_cap'],metrics['spot_price']*metrics['circulating_supply'])
            self.assertIn('e-supply',self.report['assessments'][0]['horizons']['1-3M']['evidence_ids'])
            self.assertIn('e-adoption',self.report['assessments'][0]['horizons']['1-3M']['evidence_ids'])
            self.assertEqual(m.book_calculations(ev.rows[self.ids['book']])['depth_scope'],'complete_band')

    def test_delivery_records_status_in_memo_and_manifest(self):
        with m.Run(self.path,clock=lambda:NOW) as run:r.deliver(run,self.report)
        self.assertEqual(m.read_file(self.path/'session.json')['status'],'delivered')
        self.assertIn('session.json',m.read_file(self.path/'delivery.json')['files'])
        with m.Run(self.path,clock=lambda:NOW+1200) as run:r.deliver(run,partial(self.report,self.ids))
        self.assertEqual(m.read_file(self.path/'session.json')['status'],'incomplete')


if __name__ == "__main__": unittest.main()
