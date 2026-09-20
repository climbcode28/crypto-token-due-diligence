"""Synthetic multi-asset packets. Never contacts a provider or changes a real intake."""
from copy import deepcopy
from pathlib import Path
from report_support import m, r, make_run, partial, c, AS_OF, NOW

RAW = m.read_file(Path(__file__).parent / 'fixtures/discovery-market.json')


def add_packet(run, name, excerpt, rows, assets=(), instruments=()):
    cap = {'id': name, 'source_id': 'fixture-market', 'url': 'https://fixture.invalid/'+name,
           'retrieved_at': AS_OF, 'outcome': 'usable', 'transport': 'synthetic',
           'excerpt': excerpt, 'upstream_ids': [name], 'metadata': {'role': 'exchange_identity'}}
    r.record(run, {'captures': [cap], 'evidence': rows, 'assets': list(assets), 'instruments': list(instruments)})


def make_discovery(path, *, depth='balanced', constraints=None, complete=False, truncated=False, raw_rows=None):
    source, ids = make_run(path, intake={'mode': 'discovery', 'depth': depth,
                           'constraints': {'synthetic': True, **(constraints or {})}}, history_days=180 if depth == 'deep' else 90)
    source.update(mode='discovery', depth=depth)
    with m.Run(path, clock=lambda: NOW) as run:
        original = source['assessments'][0]['asset_id']; template = deepcopy(run.evidence['assets'][0])
        book_template = deepcopy(m.lookup(run.evidence['evidence'], ids['book']))
        facts, dedup, asset_ids = [], [], []
        rows = deepcopy(RAW['rows'] if raw_rows is None else raw_rows)
        if complete: rows = [x for x in rows if x['symbol'] not in ('PERPZ','UNKZ')]
        if truncated: rows = rows[:6]
        for n, raw in enumerate(rows):
            aid, sym = raw['id'], raw['symbol']; asset_ids.append(aid)
            capid, eid = 'screen-cap-'+str(n), 'screen-facts-'+str(n)
            instrument_id = 'coinbase:ATL-USD' if aid == original else raw['venue']+':'+sym+'-USD'
            inst = {'id':instrument_id, 'asset_id':aid, 'venue':raw['venue'], 'venue_product_id':sym+'-USD',
                    'market_type':'spot', 'base':sym, 'quote':'USD', 'status':'online' if raw['active'] else 'delisted',
                    'status_evidence_ids':[eid], 'observed_at':AS_OF, 'contract_multiplier':None,
                    'funding_interval_seconds':None, 'metadata':{}}
            asset = deepcopy(template); asset.update(id=aid, name=raw['name'],symbol=sym,provider_ids={'fixture':sym},identity_evidence_ids=[eid])
            md = {k:raw[k] for k in ('category','sector','history_days','volume_scope','spot_volume_usd','pair_volume_usd')}
            md.update(kind='screen_facts', active_spot_instrument_ids=[instrument_id] if raw['active'] else [],
                      material_instrument_id=instrument_id if raw['pair_volume_usd'] is not None else None, observed_at=AS_OF)
            e = m.observation('Synthetic screening facts with explicit spot scope, usable history and observed trading status.',capid,[aid],metadata=md); e['id']=eid
            evidence=[e]; bookids=[]; concentration_id=None; leadids=[]
            if raw['depth']:
                if aid == original: bookids=[ids['book']]
                else:
                    book=deepcopy(book_template);book.update(id='screen-book-'+str(n),asset_ids=[aid],instrument_id=instrument_id,capture_ids=[capid])
                    book['metadata']['base']=sym; evidence.append(book);bookids=[book['id']]
            if raw['concentration']:
                concentration_id='screen-concentration-'+str(n)
                conc=m.observation('Largest venue share in captured spot-turnover sample.',capid,[aid],metadata={
                    'kind':'market_concentration','largest_venue_share':raw['concentration'],'scope':'spot','observed_at':AS_OF})
                conc['id']=concentration_id;evidence.append(conc)
            if raw['lead']:
                lm={'kind':'screen_lead','basis':raw['lead']}
                if raw['lead']=='catalyst': lm.update(event_at='2026-09-20T12:00:00Z',checked_at=AS_OF,status='scheduled')
                else: lm.update(current_start='2026-09-16T12:00:30Z',current_end=AS_OF,baseline_start='2026-09-15T12:00:30Z',baseline_end='2026-09-16T12:00:30Z',current_volume_usd=raw['spot_volume_usd'],baseline_volume_usd='2000000',scope='spot')
                lead=m.observation('Verified synthetic event or comparable historical volume lead.',capid,[aid],metadata=lm)
                lead['id']='screen-lead-'+str(n);evidence.append(lead);leadids=[lead['id']]
            if raw.get('wrapped_of'):
                link=m.observation('Verified wrapper represents the same Atlas exposure in this synthetic fixture.',capid,[aid,raw['wrapped_of']]);link['id']='wrapper-link';evidence.append(link)
                dedup.append({'asset_id':aid,'canonical_asset_id':raw['wrapped_of'],'kind':'wrapped_exposure','evidence_ids':[link['id']]})
            add_packet(run,capid,m.encoded(raw).decode(),evidence,[] if aid==original else [asset],[] if aid==original else [inst])
            facts.append({'asset_id':aid,'facts_evidence_id':eid,'lead_evidence_ids':leadids,'book_evidence_ids':bookids,'concentration_evidence_id':concentration_id})
        page=m.observation('Synthetic circulating market-cap ordered page.', 'screen-page',asset_ids, metadata={
            'kind':'universe_page','source_id':'fixture-market','basis':'market_cap','offset':0,'limit':len(asset_ids),
            'asset_ids':asset_ids,'observed_at':AS_OF,'exhausted':False});page['id']='universe-page'
        add_packet(run,'screen-page',m.encoded(rows).decode(),[page])
        request_count=len(asset_ids)+(6 if truncated else 0)
        data={'requested_universe':{'market_cap':request_count,'spot_volume':0},'pages':[{'source_id':'fixture-market','basis':'market_cap','offset':0,'limit':len(asset_ids),'evidence_id':'universe-page'}],
              'facts':facts,'deduplications':dedup,'lead_order':[],
              'limitations':['Only the explicitly bounded synthetic fixture population was screened. No spot-volume supplement was requested; this is not a market-wide scan.']}
        # Build initial eligibility without leads to choose every eligible lead, then restore them.
        without=deepcopy(data)
        for fact in without['facts']: fact['lead_evidence_ids']=[]
        screen=m.screening(run,without)
        eligible={x['asset_id'] for x in screen['candidates'] if x['eligibility']=='eligible'}
        data['lead_order']=[f['asset_id'] for f in facts if f['asset_id'] in eligible and f['lead_evidence_ids']]
        source['screen']={'input':data}; source['research_status']='incomplete'
        for scenario in source['review']['preliminary_scenarios']: scenario['asset_id']=original
        source['assessments'][0]['ranking']={'rank':1,'reason':'The weeks case has observed spot support and a dated event; missing depth keeps NDP unranked. Concentration is the principal downside, so this is conditional rather than an execution recommendation.','comparison_evidence_ids':[ids['book'],'e-catalyst','screen-facts-0']}
        source['summary']=c('The bounded fixture supports one conditional weeks candidate. Other names remain excluded, unknown or awaiting research; absence of a rank is not an unfavorable outlook. This report describes evidence within the stated population, not all crypto markets.', 'universe-page',ids['book'])
        source['assessments'][0]['neutral_takeaways'][0]=c('Atlas is a fictional settlement token with indirect holder economics. Its small market capitalization is not an exclusion when observed spot turnover, usable history and market quality satisfy the stated screen.', 'e-project','screen-facts-0')
        source['assessments'][0]['risks'].insert(0,c('The largest venue represents 85% of sampled spot turnover; the book is only a snapshot, and an exit could be harder if activity retreats.', 'screen-concentration-0', ids['book']))
        if depth=='deep':
            source['deep_work']=[{'asset_id':original,'lens':lens,'status':'completed','reason':reason,'evidence_ids':eids} for lens,reason,eids in (
                ('history','Extended retained history to 180 daily bars.',[ids['daily']]),
                ('catalysts','Reconciled governance timing and the separate issuance schedule.',['e-catalyst','e-supply']),
                ('economics','Cross-checked supply with repeat-user and incentive evidence.',['e-supply','e-adoption','e-economics']),
                ('counterevidence','Tested volume participation against concentration and weak holder rights.',['e-liquidity','e-economics','screen-concentration-0']))]
    return source, ids


def make_comparison(path, count=3, depth='balanced'):
    targets=[{'input':'ATL'}, {'input':'Unresolved namesake', 'asset_hint':'fixture:unknown'}, {'input':'ATL'}]
    targets += [{'input':'ATL'} for _ in range(max(0,count-3))]
    source,ids=make_run(path,intake={'mode':'comparison','depth':depth,'targets':targets},history_days=180 if depth=='deep' else 90)
    source.update(mode='comparison',depth=depth,research_status='incomplete')
    known=source['assessments'][0];unknown=partial(source,ids,True)['assessments'][0]
    unknown['asset_id']='unresolved:namesake';unknown['identity'].update(target_input=targets[1]['input'],evidence_ids=['unresolved-target'])
    unknown['neutral_takeaways']=[c('This name is not resolved; no project description is attributed to a guessed asset.','unresolved-target'),c('Ticker similarity does not establish the intended token.','unresolved-target')]
    unknown['catalysts']=[];unknown['risks']=[];unknown['gaps']=[c('Primary identity and market evidence remain unavailable.','unresolved-target')]
    for h in unknown['horizons'].values():
        h['evidence_ids']=['unresolved-target'];h['invalidation']=c('Resolve the intended identity first.','unresolved-target',levels=True)
        for status in h['critical_input_status'].values(): status.update(status='missing',reason='Unresolved target.',evidence_ids=['unresolved-target'])
    with m.Run(path,clock=lambda:NOW) as run:
        e=m.gap('No verified identity found for the requested namesake.','identity_unresolved',['unresolved:namesake']);e['id']='unresolved-target'
        asset=deepcopy(run.evidence['assets'][0]);asset.update(id='unresolved:namesake',name='Unresolved namesake',symbol='?',kind='unresolved',identity_status='unresolved',provider_ids={},identity_evidence_ids=['unresolved-target'])
        r.record(run,{'captures':[],'evidence':[e],'assets':[asset]})
    source['assessments']=[deepcopy(unknown if n==1 else known) for n in range(len(targets))]
    for n,a in enumerate(source['assessments']):
        a.update(target_index=n,comparison_note=c('Unresolved identity; no comparable price window.' if n==1 else 'Same observed windows as other resolved entries; duplicate requests reuse the same evidence.', 'unresolved-target' if n==1 else ids['daily']))
    for item in source['review']['preliminary_scenarios']: item['asset_id']=known['asset_id']
    source['coverage'] += [{**x,'asset_id':unknown['asset_id'],'availability':'not_attempted','required':False,'reason':'Unresolved identity prevents target-specific collection.','evidence_ids':['unresolved-target']} for x in source['coverage']]
    source['coverage'][-12:] = [{**x,'availability':'unavailable'} for x in source['coverage'][-12:]]
    if depth=='deep':
        source['deep_work']=[]
        for aid in (known['asset_id'],unknown['asset_id']):
            for lens,eids in (('history',[ids['daily']]),('catalysts',['e-catalyst','e-supply']),('economics',['e-economics','e-adoption']),('counterevidence',['e-supply','e-positioning'])):
                unresolved=aid==unknown['asset_id']
                source['deep_work'].append({'asset_id':aid,'lens':lens,'status':'unavailable' if unresolved else 'completed','reason':'Identity prevented deeper work.' if unresolved else 'Extended closed history and reconciled primary schedule, adoption and positioning.','evidence_ids':['unresolved-target'] if unresolved else eids})
    return source,ids


def merge_fixture_report(run, other_path, prefix):
    """Combine independent synthetic captures without carrying another run's request ledger."""
    with m.Run(other_path,clock=lambda:NOW) as other:
        source=m.read_file(other_path/'fixture-source.json')
        data=deepcopy(other.evidence)
        mapping={x['id']:prefix+x['id'] for kind in ('evidence','captures') for x in data[kind]}
        def mapped(value):
            if isinstance(value,str):return mapping.get(value,value)
            if isinstance(value,list):return [mapped(x) for x in value]
            if isinstance(value,dict):return {k:mapped(v) for k,v in value.items()}
            return value
        data=mapped(data);source=mapped(source)
        for cap in data['captures']:
            if cap['artifact_path']:
                relative='captures/'+prefix+Path(cap['artifact_path']).name
                (run.root/relative).write_bytes((other_path/cap['artifact_path']).read_bytes())
                cap['artifact_path']=relative
            cap['attempt_ids']=[]
        for kind in ('assets','instruments','captures','evidence'):
            existing={x['id'] for x in run.evidence[kind]}
            run.evidence[kind].extend(x for x in data[kind] if x['id'] not in existing)
        r.Evidence(run);run.save()
    return source
