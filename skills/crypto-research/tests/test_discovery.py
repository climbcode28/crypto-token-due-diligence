"""Observable discovery/comparison behavior, including missingness and budget boundaries."""
from copy import deepcopy
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from discovery_support import make_discovery, make_comparison, merge_fixture_report, RAW
from report_support import m, r, c, make_run, AS_OF, NOW


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'run'

    def screen(self, source):
        with m.Run(self.path,clock=lambda:NOW) as run:return m.screening(run,source['screen']['input'])

    def test_cross_exchange_smallcap_concentrated_and_threshold_boundary(self):
        source,_=make_discovery(self.path)
        screen=self.screen(source);rows={x['asset_id']:x for x in screen['candidates']}
        self.assertEqual(screen['filters']['exchange_filter'],None)
        for aid in ('coingecko:atlas-example','fixture:concentrated','fixture:boundary'):
            self.assertEqual(rows[aid]['eligibility'],'eligible')
            self.assertTrue(rows[aid]['quality_verified'])
        self.assertEqual(rows['fixture:thin']['eligibility'],'excluded')
        self.assertIn('spot_volume_usd_below_threshold',rows['fixture:thin']['reasons'])
        self.assertEqual(rows['fixture:nodepth']['eligibility'],'eligible')
        self.assertFalse(rows['fixture:nodepth']['quality_verified'])
        self.assertEqual(rows['fixture:derivatives']['eligibility'],'unknown')
        self.assertIn('spot_volume_unverified',rows['fixture:derivatives']['reasons'])
        for aid in ('fixture:stable','fixture:wrapped','fixture:delisted','fixture:leveraged','fixture:new'):
            self.assertEqual(rows[aid]['eligibility'],'excluded')
        self.assertEqual(rows['fixture:new']['disposition'],'watch_only')
        self.assertEqual(screen['unique_assets_seen'],12);self.assertEqual(screen['deduplicated_assets'],11)
        self.assertEqual(screen['status'],'partial')

    def test_kraken_and_sector_filters_are_explicit(self):
        source,_=make_discovery(self.path,constraints={'exchange_filter':'kraken','sector_filter':'meme'})
        screen=self.screen(source);rows={x['asset_id']:x for x in screen['candidates']}
        self.assertEqual(screen['shortlisted_ids'],['fixture:concentrated'])
        self.assertEqual(rows['coingecko:atlas-example']['eligibility'],'excluded')
        self.assertEqual(screen['filters']['exchange_filter'],'kraken')

    def test_threshold_overrides_and_requested_wrappers(self):
        source,_=make_discovery(self.path,constraints={'screen_thresholds':{'history_days':7,'spot_volume_usd':'1000000','pair_volume_usd':'100000'},'include_categories':['wrapped','stablecoin']})
        rows={x['asset_id']:x for x in self.screen(source)['candidates']}
        for aid in ('fixture:new','fixture:thin','fixture:wrapped','fixture:stable'):
            self.assertEqual(rows[aid]['eligibility'],'eligible')

    def test_complete_vs_truncated_population_and_failed_page(self):
        source,_=make_discovery(self.path,complete=True)
        full=self.screen(source);self.assertEqual(full['status'],'complete_within_scope')
        self.assertEqual(full['source_population'][0]['rows_received'],10)
        data=deepcopy(source['screen']['input']);data['requested_universe']['market_cap']=20
        with m.Run(self.path,clock=lambda:NOW) as run:
            gap=m.gap('Second page timed out.','transport_error');gap['id']='failed-page'
            r.record(run,{'captures':[],'evidence':[gap]})
            data['pages'].append({'source_id':'fixture-market','basis':'market_cap','offset':10,'limit':10,'evidence_id':'failed-page'})
            partial=m.screening(run,data)
        self.assertEqual(partial['status'],'partial');self.assertEqual(partial['pages_received'],1)
        self.assertEqual(partial['pages_requested'],2);self.assertEqual(partial['unique_assets_seen'],10)

    def test_truncated_fixture_never_becomes_a_complete_scan(self):
        source,_=make_discovery(self.path,truncated=True)
        screen=self.screen(source)
        self.assertEqual(screen['unique_assets_seen'],6)
        self.assertEqual(screen['requested_universe']['market_cap'],12)
        self.assertEqual(screen['status'],'partial')

    def test_page_overlap_and_unverified_deduplication_rejected(self):
        source,_=make_discovery(self.path);data=source['screen']['input']
        with m.Run(self.path,clock=lambda:NOW) as run:
            broken=deepcopy(data);broken['pages'].append(deepcopy(broken['pages'][0]))
            with self.assertRaises(m.Invalid):m.screening(run,broken)
            broken=deepcopy(data);broken['deduplications'][0]['evidence_ids']=['e-project']
            with self.assertRaises(m.Invalid):m.screening(run,broken)

    def test_leads_need_real_baseline_not_gainers_and_no_slot_filling(self):
        source,_=make_discovery(self.path);data=source['screen']['input']
        with m.Run(self.path,clock=lambda:NOW) as run:
            screen=m.screening(run,data);self.assertEqual(len(screen['shortlisted_ids']),3)
            lead=m.lookup(run.evidence['evidence'],'screen-lead-1');lead['metadata']['baseline_end']=AS_OF
            with self.assertRaises(m.Invalid):m.screening(run,data)

    def test_partial_discovery_render_and_saved_final_dispositions(self):
        source,_=make_discovery(self.path)
        with m.Run(self.path,clock=lambda:NOW) as run:
            result=r.deliver(run,source)
        saved=m.read_file(self.path/'report.json');report=(self.path/'report.md').read_text()
        self.assertEqual(result['status'],'ok');self.assertEqual(result['research_status'],'incomplete')
        self.assertEqual(saved['screen']['candidates'][0]['disposition'],'ranked')
        self.assertIn('85%',report);self.assertIn('cross',report);self.assertIn('1–3 months',report)
        self.assertIn('unranked',report);self.assertIn('unknown',report)
        self.assertTrue((self.path/'delivery.json').exists())
        self.assertLess(result['words'],900)

    def test_missing_or_stale_book_forbids_rank_but_retains_watch_candidate(self):
        source,ids=make_discovery(self.path)
        source['screen']['input']['facts'][0]['book_evidence_ids']=[]
        with m.Run(self.path,clock=lambda:NOW) as run:
            with self.assertRaises(m.Invalid):r.validate(run,source)
            source['screen']={'input':source['screen']['input']};source['assessments'][0]['ranking']=None
            r.deliver(run,source)
        saved=m.read_file(self.path/'report.json')
        self.assertEqual(saved['screen']['candidates'][0]['disposition'],'watch_only')

    def test_no_qualified_results_is_valid_with_all_exclusions_recorded(self):
        source,ids=make_discovery(self.path,complete=True,constraints={'exchange_filter':'absent-venue'})
        source.update(assessments=[],research_status='reviewed')
        source['summary']=c('No sufficiently supported opportunities were found in this bounded screen.','universe-page')
        source['coverage']=[{**x,'asset_id':None} for x in source['coverage']]
        with m.Run(self.path,clock=lambda:NOW) as run:r.deliver(run,source)
        saved=m.read_file(self.path/'report.json')
        self.assertEqual(saved['screen']['status'],'complete_within_scope');self.assertFalse(saved['screen']['shortlisted_ids'])
        self.assertIn('No sufficiently supported ranked opportunities',(self.path/'report.md').read_text())

    def test_materialized_counts_cannot_be_forged(self):
        source,_=make_discovery(self.path)
        with m.Run(self.path,clock=lambda:NOW) as run:
            r.validate(run,source);source['screen']['unique_assets_seen']=500
            with self.assertRaises(m.Invalid):r.validate(run,source)

    def test_comparison_preserves_unknown_duplicate_and_long_list(self):
        source,_=make_comparison(self.path,count=18)
        with m.Run(self.path,clock=lambda:NOW) as run:r.deliver(run,source)
        saved=m.read_file(self.path/'report.json');report=(self.path/'report.md').read_text()
        self.assertEqual(len(saved['assessments']),18)
        self.assertEqual(saved['assessments'][1]['horizons']['1-3W']['outlook'],'insufficient_evidence')
        self.assertIn('18',report);self.assertIn('Unresolved namesake',report)
        self.assertIn('Insufficient evidence / Not assessed',report)
        self.assertIn('duplicate requests reuse',report)

    def test_comparison_dropped_reordered_or_incompatible_target_rejected(self):
        source,_=make_comparison(self.path)
        with m.Run(self.path,clock=lambda:NOW) as run:
            broken=deepcopy(source);broken['assessments'].pop()
            with self.assertRaises(m.Invalid):r.validate(run,broken)
            broken=deepcopy(source);broken['assessments'][2]['target_index']=0
            with self.assertRaises(m.Invalid):r.validate(run,broken)
            broken=deepcopy(source);broken['assessments'][1]['identity']['status']='verified'
            with self.assertRaises(m.Invalid):r.validate(run,broken)

    def test_deep_evidence_differs_while_front_page_stays_concise(self):
        source,ids=make_discovery(self.path,depth='deep')
        with m.Run(self.path,clock=lambda:NOW) as run:
            self.assertEqual(run.intake['limits']['helper_attempts'],240)
            self.assertEqual(float(m.epoch(run.intake['deadline_at']))-NOW,2400)
            self.assertEqual(len(m.lookup(run.evidence['evidence'],ids['daily'])['metadata']['rows']),180)
            result=r.deliver(run,source)
            broken=deepcopy(source);broken.pop('deep_work')
            with self.assertRaises(m.Invalid):r.validate(run,broken)
            broken=deepcopy(source);broken['deep_work'][0]['evidence_ids']=[ids['series']]
            with self.assertRaises(m.Invalid):r.validate(run,broken)
        self.assertLess(result['words'],900);self.assertIn('Deep research:',(self.path/'report.md').read_text())
        self.assertIn('180 daily bars',(self.path/'evidence.md').read_text())

    def test_multi_cutoff_cannot_dispatch_or_refill(self):
        source,_=make_discovery(self.path)
        with m.Run(self.path,clock=lambda:NOW+960) as run:
            result=r.reserve_host(run,{'source_id':'new-source','operation':'open','url':'https://fixture.invalid/fact','fact_id':'later'})
            self.assertEqual(result['reason_code'],'budget_stop')
            self.assertEqual(float(m.epoch(run.intake['deadline_at']))-NOW,1200)

    def test_candidate_funnel_caps_balanced_and_deep_without_losing_overflow(self):
        rows=[deepcopy(RAW['rows'][0])]
        for n in range(23):
            row=deepcopy(RAW['rows'][1]);row.update(id='fixture:lead-'+str(n),symbol='L'+str(n),name='Lead '+str(n))
            rows.append(row)
        for depth,limit in (('balanced',10),('deep',20)):
            path=Path(self.tmp.name)/depth
            source,_=make_discovery(path,depth=depth,raw_rows=rows)
            with m.Run(path,clock=lambda:NOW) as run:
                screen=m.screening(run,source['screen']['input'])
                self.assertEqual(len(screen['shortlisted_ids']),limit)
                self.assertEqual(len(screen['input']['lead_order']),24)
                self.assertEqual(len(screen['candidates']),24)
                self.assertTrue(all(x['disposition']=='watch_only' for x in screen['candidates'][limit:]))

    def test_spot_volume_supplement_deduplicates_provider_ids(self):
        source,_=make_discovery(self.path)
        data=source['screen']['input'];data['requested_universe']['spot_volume']=2
        with m.Run(self.path,clock=lambda:NOW) as run:
            page=deepcopy(m.lookup(run.evidence['evidence'],'universe-page'));page['id']='spot-page'
            page['asset_ids']=page['asset_ids'][:2]
            page['metadata'].update(basis='spot_volume',limit=2,asset_ids=page['asset_ids'])
            r.record(run,{'captures':[],'evidence':[page]})
            data['pages'].append({'source_id':'fixture-market','basis':'spot_volume','offset':0,'limit':2,'evidence_id':'spot-page'})
            screen=m.screening(run,data)
        self.assertEqual(screen['unique_assets_seen'],12)
        self.assertEqual(sum(x['rows_received'] for x in screen['source_population']),14)
        self.assertEqual(screen['pages_received'],2)

    def test_stale_quality_excludes_rank_without_destroying_screen_history(self):
        source,_=make_discovery(self.path)
        with m.Run(self.path,clock=lambda:NOW+901) as run:
            screen=m.screening(run,source['screen']['input'])
            self.assertFalse(screen['candidates'][0]['quality_verified'])
            self.assertEqual(screen['candidates'][0]['eligibility'],'eligible')
            with self.assertRaises(m.Invalid):r.validate(run,source)

    def test_ties_and_no_favorable_quota_preserve_all_horizons(self):
        rows=[deepcopy(RAW['rows'][0]),deepcopy(RAW['rows'][1])]
        rows[1].update(id='coingecko:bitcoin',symbol='BTC',name='Bitcoin',venue='coinbase')
        source,_=make_discovery(self.path,raw_rows=rows)
        other=Path(self.tmp.name)/'btc';btc,_=make_run(other,'btc')
        m.atomic(other,'fixture-source.json',btc)
        with m.Run(self.path,clock=lambda:NOW) as run:
            btc=merge_fixture_report(run,other,'btc-')
            second=btc['assessments'][0];second['ranking']={'rank':1,'reason':'The weeks evidence is mixed on both assets with comparable observed quality; no precise difference is supported.','comparison_evidence_ids':btc['summary']['evidence_ids'],'tie_reason':'Neither weeks thesis dominates on current evidence.'}
            source['assessments'].append(second)
            source['assessments'][0]['ranking']['tie_reason']='Neither weeks thesis dominates on current evidence.'
            source['coverage'] += btc['coverage']
            source['review']['preliminary_scenarios'] += [{**p,'asset_id':second['asset_id']} for p in btc['review']['preliminary_scenarios']]
            source['review']['checks'] += btc['review']['checks']
            source['research_status']='reviewed'
            for a in source['assessments']:a['horizons']['1-3W']['outlook']='mixed'
            source['summary']=c('Two synthetic cases have mixed weeks outlooks; this exercise imposes no positive-result quota.','universe-page')
            r.deliver(run,source)
            broken=deepcopy(source);broken['assessments'][1]['ranking'].pop('tie_reason')
            with self.assertRaises(m.Invalid):r.validate(run,broken)
            broken=deepcopy(source);broken['assessments'][1]['horizons']['1-3W']['critical_input_status']['structure']['evidence_ids']=source['assessments'][0]['horizons']['1-3W']['critical_input_status']['structure']['evidence_ids']
            with self.assertRaises(m.Invalid):r.validate(run,broken)
        saved=m.read_file(self.path/'report.json')
        self.assertEqual(saved['screen']['status'],'complete_within_scope')
        self.assertEqual([a['ranking']['rank'] for a in saved['assessments']],[1,1])
        self.assertTrue(all(a['horizons']['1-3W']['outlook']=='mixed' for a in saved['assessments']))
        self.assertIn('Tie:',(self.path/'report.md').read_text())

    def test_deep_comparison_keeps_unresolved_entry_and_records_unequal_effort(self):
        source,_=make_comparison(self.path,depth='deep')
        with m.Run(self.path,clock=lambda:NOW) as run:r.deliver(run,source)
        saved=m.read_file(self.path/'report.json')
        self.assertEqual(len(saved['assessments']),3)
        self.assertEqual(len(saved['deep_work']),8)
        self.assertEqual(sum(x['status']=='unavailable' for x in saved['deep_work']),4)
        self.assertIn('4/8 additional',(self.path/'report.md').read_text())

    def test_bulk_adapter_saves_actual_page_membership(self):
        from report_support import FIX, packet
        m.init_run(self.path,{'request':'Bounded discovery','mode':'discovery','constraints':{'synthetic':True}},NOW)
        with m.Run(self.path,clock=lambda:NOW,sleeper=lambda _:None) as run:
            result=m.fetch(run,{'source_id':'coingecko','operation':'markets','parameters':{'page':1,'per_page':2}},True,transport=lambda *_:packet(FIX['coingecko']))
            page=next(e for e in run.evidence['evidence'] if e['metadata'].get('kind')=='universe_page')
            data={'requested_universe':{'market_cap':2,'spot_volume':0},'pages':[{'source_id':'coingecko','basis':'market_cap','offset':0,'limit':2,'evidence_id':page['id']}],'facts':[],'deduplications':[],'lead_order':[],'limitations':['Only page membership was captured; eligibility has not been examined.']}
            screen=m.screening(run,data)
            self.assertEqual(screen['unique_assets_seen'],1)
            self.assertTrue(page['metadata']['exhausted'])
            self.assertEqual(screen['status'],'partial')
            self.assertEqual(screen['candidates'][0]['review_stage'],'unexamined')

    def test_deep_work_cannot_credit_another_assets_evidence(self):
        source,_=make_comparison(self.path,depth='deep')
        with m.Run(self.path,clock=lambda:NOW) as run:
            for item in source['deep_work']:
                if item['asset_id']=='unresolved:namesake' and item['lens']!='history':
                    item.update(status='completed',evidence_ids=['e-economics'])
            with self.assertRaisesRegex(m.Invalid,'target-scoped'):r.validate(run,source)

    def test_applied_dedup_is_separate_from_low_volume_exclusion(self):
        source,_=make_discovery(self.path,constraints={'include_categories':['wrapped']})
        data=source['screen']['input']
        with m.Run(self.path,clock=lambda:NOW) as run:
            row=next(e for e in run.evidence['evidence'] if e['metadata'].get('kind')=='screen_facts' and e['asset_ids']==['fixture:wrapped'])
            row['metadata']['spot_volume_usd']='1000000'
            data['lead_order'].remove('fixture:wrapped')
            screen=m.screening(run,data)
            wrapper=next(c for c in screen['candidates'] if c['asset_id']=='fixture:wrapped')
        self.assertEqual(wrapper['eligibility'],'excluded')
        self.assertEqual(screen['deduplicated_assets'],12)
        self.assertNotIn('duplicate_wrapped_exposure',wrapper['reasons'])

    def test_finalized_duplicate_does_not_require_redundant_market_facts(self):
        source,_=make_discovery(self.path,complete=True);data=source['screen']['input']
        data['facts']=[f for f in data['facts'] if f['asset_id']!='fixture:wrapped']
        with m.Run(self.path,clock=lambda:NOW) as run:screen=m.screening(run,data)
        self.assertEqual(screen['status'],'complete_within_scope')
        self.assertEqual(screen['deduplicated_assets'],9)
        wrapper=next(c for c in screen['candidates'] if c['asset_id']=='fixture:wrapped')
        self.assertEqual(wrapper['review_stage'],'screened')

    def test_unknown_market_status_preserves_independent_known_category(self):
        source,_=make_discovery(self.path);data=source['screen']['input']
        with m.Run(self.path,clock=lambda:NOW) as run:
            for eid in ('screen-facts-3','screen-facts-9'):
                md=m.lookup(run.evidence['evidence'],eid)['metadata']
                md.update(active_spot_instrument_ids=None,pair_volume_usd=None,material_instrument_id=None)
            screen=m.screening(run,data)
        rows={x['asset_id']:x for x in screen['candidates']}
        self.assertEqual(rows['fixture:stable']['eligibility'],'excluded')
        self.assertIn('excluded_category_stablecoin',rows['fixture:stable']['reasons'])
        self.assertNotIn('no_confirmed_active_spot_market',rows['fixture:stable']['reasons'])
        self.assertEqual(rows['fixture:boundary']['eligibility'],'unknown')
        self.assertIn('active_spot_status_unknown',rows['fixture:boundary']['reasons'])

    def test_supplied_packet_does_not_claim_market_cap_order_or_expand_caps(self):
        source,_=make_discovery(self.path);data=source['screen']['input']
        data['requested_universe']={'market_cap':0,'spot_volume':0,'candidate_packet':12}
        data['pages'][0]['basis']='candidate_packet'
        with m.Run(self.path,clock=lambda:NOW) as run:
            m.lookup(run.evidence['evidence'],'universe-page')['metadata']['basis']='candidate_packet'
            r.deliver(run,source)
            broken=deepcopy(data);broken['requested_universe']['market_cap']=500
            broken['requested_universe']['candidate_packet']=101
            with self.assertRaises(m.Invalid):m.screening(run,broken)
        report=(self.path/'report.md').read_text()
        self.assertIn('12 supplied candidates',report)
        saved=m.read_file(self.path/'report.json')
        self.assertEqual(saved['screen']['source_population'][0]['basis'],'candidate_packet')

    def test_empty_output_omits_table_and_horizon_links_resolve(self):
        source,_=make_discovery(self.path)
        with m.Run(self.path,clock=lambda:NOW) as run:r.deliver(run,source)
        report=(self.path/'report.md').read_text();memo=(self.path/'evidence.md').read_text()
        for hid in r.HORIZONS:
            self.assertIn('evidence.md#view-0-'+hid,report)
            self.assertIn('id="view-0-'+hid+'"',memo)
        source['assessments']=[];source['coverage']=[{**x,'asset_id':None} for x in source['coverage']]
        source['screen']={'input':source['screen']['input']}
        with m.Run(self.path,clock=lambda:NOW) as run:r.deliver(run,source)
        self.assertNotIn('| Asset / rank |',(self.path/'report.md').read_text())

    def test_deep_history_cannot_count_gap_between_two_distant_candles(self):
        source,ids=make_discovery(self.path,depth='deep')
        with m.Run(self.path,clock=lambda:NOW) as run:
            md=m.lookup(run.evidence['evidence'],ids['daily'])['metadata'];md['rows']=[md['rows'][0],md['rows'][-1]]
            with self.assertRaisesRegex(m.Invalid,'deep history'):r.validate(run,source)

    def test_unknown_market_status_rejects_other_falsy_types(self):
        source,_=make_discovery(self.path)
        with m.Run(self.path,clock=lambda:NOW) as run:
            md=m.lookup(run.evidence['evidence'],'screen-facts-3')['metadata']
            for invalid in (False,0,"",{}):
                with self.subTest(value=invalid):
                    md['active_spot_instrument_ids']=invalid
                    with self.assertRaises(m.Invalid):m.screening(run,source['screen']['input'])

    def test_cli_discovery_render_stays_offline(self):
        source,_=make_discovery(self.path)
        cmd=[sys.executable,str(Path(r.__file__)),'render','-','--run',str(self.path),'--as-of',AS_OF]
        result=subprocess.run(cmd,input=m.encoded(source),capture_output=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        self.assertEqual(result.returncode,0,result.stdout);self.assertEqual(result.stderr,b'')


if __name__=='__main__':unittest.main()
