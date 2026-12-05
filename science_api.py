"""Shared protected scientific workspace operations. The transport does not own scientific state."""
from functools import lru_cache
import json
from pathlib import Path
import clinical_space
import discovery_ext
import economics_ext
import evidence_chain as chain
import module_versions
import run_core
from store import BASE, PLAN, curated_source_manifest,db,dossier,edit,now,sha,dump

def require_asset(aid):
    if not isinstance(aid,str) or not 1<=len(aid)<=240:raise ValueError('Нужен идентификатор актива')
    with db() as c:return dossier(c,aid)

def _curated_fda_sources(c,aid,urls,at):
    from curated_evidence import current_source
    pins=curated_source_manifest().get(aid,[])
    admitted=[]
    for url in sorted(urls):
        row=current_source(c,aid,url,at,'FDA',allowed_hashes={p['source_hash'] for p in pins if p['url']==url})
        if not row or row['mime']!='application/pdf':return []
        admitted.append({k:row[k] for k in ('id','hash','url','captured','source')})
    return admitted

def clinical_view(aid,opts):
    require_asset(aid)
    import clinical_papers
    if aid in clinical_papers.PAPERS:
        with db() as c:record=clinical_papers.latest_observation(c,aid,opts.get('as_of'))
        return clinical_papers.profile(aid,opts,record)
    if aid not in ('capivasertib','lecanemab','donanemab'):
        from protocol_space import protocol_profile
        with db() as c:
            c.execute('BEGIN')
            return protocol_profile(c,aid,opts)
    cutoff=chain.iso(opts['as_of']) if opts.get('as_of') else now()
    dated={'as_of':cutoff[:10]} if opts.get('as_of') else {}
    profile=clinical_space.clinical_profile(aid,dated)
    urls={o['source']['url'] for o in profile['observations']}
    with db() as c:
        c.execute('BEGIN')
        sources=_curated_fda_sources(c,aid,urls,cutoff)
    if not sources:
        return dict(schema=profile['schema'],asset_id=aid,name=profile['name'],kind=profile['kind'],as_of=opts.get('as_of'),
                    status='unavailable_as_of' if profile['status']=='unavailable_as_of' else 'source_unavailable',
                    study_id=None,regulatory_action_date=None,approval_status='unknown_from_source',current_regulatory_status='unknown',
                    replay_eligible=False,expert_review_status='not_granted',evidence_clock='local_capture',scope={},
                    observations=[],bindings=[],provenance=[],archived_sources=[],graph={'nodes':[],'edges':[]},
                    unknowns=['В локальном срезе отсутствует подтверждённая версия первоисточника.'])
    if 'cohort' in opts or 'comparison' in opts:
        profile=clinical_space.clinical_profile(aid,dict(opts,**dated))
    return dict(profile,as_of=opts.get('as_of'),archived_sources=sources,evidence_clock='local_capture')

def route_review(body):
    aid=body.get('asset_id')
    valid=discovery_ext.validate_route_evidence(require_asset(aid),body['evidence'])
    return edit(aid,int(body['version']),'route_evidence',valid,body['request_id'])

@lru_cache(maxsize=1)
def method_records():
    return json.loads((PLAN/'method_registry.json').read_text())['records']

def make_run(body):
    aid=body.get('asset_id')
    if not isinstance(aid,str):raise ValueError('Укажите актив')
    context=run_core.local_context(aid,cutoff=body.get('cutoff'),private=True,route=body.get('route','license_import'),territory=body.get('territory','RU'),**{k:body[k] for k in ('company','company_version','indication','population','horizon','site') if k in body})
    return run_core.create(dict({'auto_advance':True},**body),context)

@lru_cache(maxsize=1)
def reference_benchmark():
    from cycle_bench import benchmark
    return benchmark()

def validation():
    folder=BASE/'cycle_results'
    if (folder/'BENCHMARK_RESULTS.json').is_file():summary=json.loads((folder/'BENCHMARK_RESULTS.json').read_text())
    else:summary={'status':'staging','checks':[],'cases':[]}
    h=reference_benchmark()
    return dict(**{k:v for k,v in summary.items() if k not in ('benchmark','clinical_counterexamples')},benchmark=h,clinical_counterexamples=clinical_space.counterexamples())

def dispatch(operation,body):
    if operation.startswith("results-dossier/"):
        from result_dossier_service import dispatch as result_dossier
        return result_dossier(operation[len("results-dossier/"):],body)
    if operation=="execution/preflight":
        from execution_availability import preflight
        return preflight(body.get("mode", "FULL"))
    if operation=="review12/bench":
        import bench12
        rows=body.get("rows")
        if type(rows)!=list or len(rows)>500:raise ValueError("Требуется массив до 500 пар")
        return bench12.evaluate(rows)
    if operation=="obs/value":
        import obs_value
        return obs_value.analyze(body)
    if operation.startswith("river/"):
        import river
        return river.dispatch(operation[6:],body)
    if operation.startswith("prism/"):
        import prism
        return prism.dispatch(operation[6:],body)
    if operation.startswith("fast/"):
        import fast_gate
        return fast_gate.dispatch(operation[5:],body)
    if operation.startswith("decisions/"):
        import decision_hub
        return decision_hub.dispatch(operation[10:],body)
    if operation.startswith("quality/"):
        import quality_board
        return quality_board.dispatch(operation[8:],body)
    if operation == "ask/deepen":
        from candidate_deepening import dispatch as deepen
        return deepen(body)
    if operation == "ask/deep-research-handoff":
        from deep_research_handoff import prepare
        return prepare(body)
    if operation.startswith("ask/"):
        import query_engine
        return query_engine.dispatch(operation[4:],body)
    aid=body.get('asset_id')
    opts={k:v for k,v in body.items() if k!='asset_id'}
    if operation.startswith('studio/'):
        from decision_workspace import dispatch as workspace
        return workspace(operation[7:],body)
    if operation=='price/reconcile':
        from price_bridge import reconcile
        return reconcile(body)
    if operation=='price/project':
        from price_projection import project
        return project(body)
    if operation=='lineage/impact':
        from lineage_rebuild import impact
        return impact(body)
    if operation.startswith('claim-comparison/'):
        from claim_comparison import dispatch as compare_claims
        return compare_claims(operation.split('/')[-1],body)
    if operation.startswith('screen-review/'):
        from screening_review import operator_action
        from store import DATA
        return operator_action(operation.split('/')[-1],body,DATA/'radar.sqlite3')
    if operation.startswith('screening/'):
        from screening_audit import dispatch as screen
        return screen(operation.split('/')[-1],body)
    if operation.startswith('linked/'):
        from linked_portfolio import dispatch as portfolios
        return portfolios(operation.split('/')[-1],body)
    if operation=='patents/status':
        from patent_landscape import status
        return status(aid,body.get('as_of'))
    if operation=='patents/refresh':
        from patent_landscape import refresh
        return refresh(aid)
    if operation=='run/create':return make_run(body)
    if operation=='ru-market':
        import ru_market
        with db() as c:return ru_market.market_view(c,body)
    if operation=='ru-market/import':
        import ru_market
        with db(True) as c:return ru_market.import_lines(c,body)
    if operation=='ru-market/fx':
        import ru_market
        return ru_market.capture_fx(body)
    if operation=='ru-market/value':
        import ru_market
        with db() as c:return ru_market.valuation(c,body)
    if operation=='expert/gate-template':
        import evidence_bridge
        with db() as c:
            c.execute("BEGIN")
            return evidence_bridge.prepare(c,body)
    if operation.startswith('expert/'):
        from expert_desk import operator_action
        from store import DATA
        return operator_action(operation.split('/')[1],body,DATA/'radar.sqlite3')
    if operation=='competition':
        from competition_change import compare
        return compare(opts)
    if operation.startswith('entity/'):
        import entity_workbench as entity
        method={'entity/list':entity.list_entities,'entity/propose':entity.propose,'entity/compare':entity.compare,'entity/review':entity.review,'entity/revert':entity.revert,'entity/novelty':entity.novelty}.get(operation)
        if not method:raise KeyError('Неизвестная операция идентификации')
        return method(body)
    if operation=='run/list':return run_core.list_runs(limit=body.get('limit',50))
    if operation=='run/capabilities':return run_core.capabilities()
    if operation=='run/events':
        from run_stream import page
        return page(body['id'],body.get('after',0),body.get('limit',96))
    if operation=='run/status':return run_core.status(body['id'])
    if operation=='run/advance':return run_core.advance(body['id'],steps=body.get('steps',1),request_id=body.get('request_id'),expected_version=body.get('expected_version'))
    if operation in ('run/pause','run/resume','run/cancel'):
        control={'run/pause':run_core.pause,'run/resume':run_core.resume,'run/cancel':run_core.cancel}[operation]
        return control(body['id'],request_id=body.get('request_id'),expected_version=body.get('expected_version'))
    if operation=='radar':
        with db() as c:return discovery_ext.radar_query(c,body)
    if operation=='issue':
        with db() as c:return discovery_ext.radar_issue(c,body)
    if operation=='cases':return discovery_ext.capture_case_series(body)
    if operation=='regulatory':return discovery_ext.capture_regulatory(body)
    if operation=='national':
        with db() as c:return discovery_ext.national_approvals(c,body)
    if operation=='decision-issue':
        with db() as c:
            import entity_workbench
            result=discovery_ext.decision_issue(c,body)
            result['entity_resolution']=entity_workbench.issue_projection(c,result['before'],result['after'],body)
            return result
    if operation=='discover':return discovery_ext.discover_early(body)
    if operation=='identity':return discovery_ext.resolve_identity(body['left'],body['right'])
    if operation=='routes':return discovery_ext.product_routes(require_asset(aid),opts)
    if operation=='route_evidence':return route_review(body)
    if operation=='clinical':return clinical_view(aid,opts)
    if operation=='cohort':return clinical_space.cohort_analysis(opts)
    if operation=='binding':return clinical_space.binding_check(opts)
    if operation=='method_gate':return clinical_space.method_gate(opts)
    if operation=='clinical_experiment':return clinical_space.scientific_calculation(body['method'],body.get('inputs',{}))
    if operation=='ledger_example':
        from economics_ledger import ledger_example
        return ledger_example(body.get('horizon',24),body.get('duration',6),body.get('year',2027))
    if operation=='families':
        with db() as c:return discovery_ext.evidence_families(c,body)
    if operation=='publications':return discovery_ext.capture_publications(body)
    if operation=='economy':return economics_ext.economic_case(opts)
    if operation=='portfolio':return economics_ext.portfolio_case(opts)
    if operation=='evidence':return chain.graph(aid,body.get('as_of'))
    if operation=='claim':return chain.propose_claim(aid,body['key'],body['payload'],body['request_id'])
    if operation=='scope_review':return chain.scope_review(body)
    if operation=='recalculate':return chain.recalculate(body,economics_ext.economic_case)
    if operation=='cohort_geometry':
        from cohort_geometry import geometry_case
        return geometry_case(opts)
    if operation=='run/acquisition_artifact':return run_core.acquisition_artifact(body['id'],body['hash'])
    if operation=='challenge':return chain.challenge(body)
    if operation=='cohort/save':return chain.save_cohort(body)
    if operation=='bind':return chain.bind(body)
    if operation=='save_calculation':return chain.save_calculation(body,economics_ext.economic_case)
    if operation=='route_decision':return chain.save_decision(body)
    if operation=='factory/versions':return module_versions.releases()
    if operation=='factory/activate':return module_versions.activate(body)
    if operation=='factory/calculate':return module_versions.by_version(body)
    if operation=='methods':
        from decision_lab import catalogue
        return catalogue(method_records())
    if operation=='method':
        from decision_lab import execute
        return execute(body['id'],body.get('inputs'))
    if operation=='validation':return validation()
    if operation=='benchmark':return reference_benchmark()
    if operation=='export/create':
        from dossier_export import create
        return create(body)
    if operation=='export':
        if opts.get('as_of'):raise ValueError('Исторический экспорт доступен через срез графа доказательств')
        from curated_evidence import project_dossier
        with db() as c:
            c.execute('BEGIN')
            data=project_dossier(c,dossier(c,aid),now())
        import export_rights
        result={'format':'pharma-radar-dossier/2','exported_at':now(),'dossier':data,'knowledge':chain.graph(aid),'clinical':clinical_view(aid,{}),'routes':discovery_ext.product_routes(data,{}),'scope':'private_workspace','method_definitions':'versioned_typed_contracts'}
        return export_rights.legacy_export(result,export_rights.denied_hashes())
    raise KeyError('Неизвестная научная операция')

