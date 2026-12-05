#!/usr/bin/env python3
"""Read-only AST audit of ordinary dossier reachability and scientific surfaces.

This script imports no PHARMA RADAR application module and opens no database.
Reachability is conservative, not proof that a branch executed. Arguments that
reference functions passed to wrappers/executors are tracked as potential calls.
Run with repeated --repo label=/absolute/path; only --output writes a file.
"""
import argparse
import ast
from collections import defaultdict, deque
import hashlib
import json
from pathlib import Path
import subprocess

SCIENTIFIC_MODULES = (
    'clinical_space','decision_clinic','decision_quantitative','clinical_arm_scope',
    'claim_comparison','decision_metric_coverage','clinical_papers','clinical_review12',
    'decision_lab','bounded_outcomes','cohort_geometry','models','decision_policy',
    'decision_policy_v2','decision_econ','economics_ext','economics_ledger',
    'indication_economics','portfolio_frontier','obs_value','route_scenarios',
    'competition_change','price_projection','price_bridge','formula_spec',
    'protocol_space','dossier_evidence','evidence_chain','science_api','science_mcp',
    'quality_history','quality_early','quality_head_to_head','quality_company_comparison',
    'quality_game','quality_peers','bench12','decision_audit','clinical_statistics',
    'clinical_intelligence','clinical_criterion_requirements','clinical_registry_results',
    'clinical_intelligence_report','decision_depth','quality_literature',
)
ROOTS = {
    'ordinary_dossier': ['decision_hub.make'],
    'ordinary_run': ['decision_hub._run15'],
    'decision_export': ['decision_export.card', 'decision_export.report'],
    'explicit_science_api': ['science_api.dispatch'],
}
DESCRIPTIONS = {
    'clinical_space':'Curated three-asset profiles; cohort/estimand admission; finite educational analytical operators.',
    'decision_clinic':'CT.gov parsing, arm-linked summary, primary results and safety display.',
    'decision_quantitative':'v5.6 staged native-unit Wilson/Newcombe analysis; separate from main af926cf.',
    'clinical_arm_scope':'Candidate, regimen, comparator binding; interval and safety denominator checks.',
    'claim_comparison':'Explicit source-dependent assertion comparison, not pooled clinical estimation.',
    'decision_metric_coverage':'Native-unit observed evidence vs unknown MCDA scales.',
    'clinical_papers':'Paper scope checks and scientific sources; not general meta-analysis.',
    'clinical_review12':'Cross-check candidate contrasts and denominator sufficiency.',
    'decision_lab':'55 finite operators with explicit inputs; examples are not fitted clinical models.',
    'bounded_outcomes':'Identification bounds under missing outcomes/support restrictions.',
    'cohort_geometry':'Exact symbolic cohort overlap/cell counting, not causal transport by itself.',
    'models':'Simple scenario economics and exhaustive small portfolio optimization.',
    'decision_policy':'Explicit finite policies/information calculations; no learned clinical forecast.',
    'decision_policy_v2':'MCDA with uncalibrated scenario weights, missing-value bounds and evidence gates.',
    'decision_econ':'Scoped economic inputs and scenarios; requires verified population/price/costs.',
    'economics_ext':'Calendar scenarios, sensitivity and conditional portfolio economics.',
    'economics_ledger':'Typed treatment/shipment/risk cash-flow ledger.',
    'indication_economics':'Indication-specific economics; cannot substitute survival for exposure.',
    'portfolio_frontier':'Exact finite feasible portfolio frontier.',
    'obs_value':'One-step value of information from supplied probabilities/utilities.',
    'route_scenarios':'Conditional comparison of economic routes with explicit assumptions.',
    'competition_change':'Changes to conditional economic competition assumptions.',
    'price_projection':'Scenario price calendar using supplied economics.',
    'price_bridge':'Binding documented prices to typed economic inputs.',
    'formula_spec':'Restricted scalar formula evaluation, not scientific validation.',
    'protocol_space':'Protocol metadata and scope evidence extraction.',
    'dossier_evidence':'Typed dated observations and route requirements.',
    'evidence_chain':'Storage and validation of versioned claims/dependencies.',
    'quality_history':'History/capture QA including Wilson intervals, not a candidate-effect model.',
    'clinical_intelligence':'Source-scoped scientific contract, reproducible calculation lineage and abstentions.',
    'clinical_registry_results':'Hashed complete outcome/safety table capture and guarded arm projection.',
    'clinical_intelligence_report':'Revalidated escaped HTML projection; facts and computations remain separate.',
    'clinical_statistics':'Guarded effect sizes, evidence synthesis, survival/competing risks and finite NMA.',
    'clinical_criterion_requirements':'Twelve criteria mapped to semantic data obligations and research tasks; no scores.',
    'decision_depth':'v5.6 adaptive dossier deepening, quantitative calculation and research-gap planning.',
    'quality_literature':'Separate literature quality/retrieval assessment surface.',
}

class Definitions(ast.NodeVisitor):
    def __init__(self, module):
        self.module=module
        self.stack=[]
        self.rows={}
    def visit_ClassDef(self,node):
        self.stack.append(node.name); self.generic_visit(node); self.stack.pop()
    def visit_FunctionDef(self,node):
        name='.'.join([self.module,*self.stack,node.name])
        self.rows[name]=node
        self.stack.append(node.name); self.generic_visit(node); self.stack.pop()
    visit_AsyncFunctionDef=visit_FunctionDef

def local_nodes(node):
    """Walk one function, excluding bodies of nested functions/classes."""
    yield node
    for child in ast.iter_child_nodes(node):
        if isinstance(child,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            continue
        yield from local_nodes(child)

def git_head(root):
    p=subprocess.run(['git','-C',str(root),'rev-parse','HEAD'],text=True,capture_output=True)
    return p.stdout.strip() if p.returncode==0 else None

def analyze(root, label):
    files={p.stem:p for p in sorted(root.glob('*.py')) if not p.name.startswith('test_')}
    trees={m:ast.parse(p.read_text(encoding='utf-8'),filename=str(p)) for m,p in files.items()}
    defs={}
    aliases={}
    for module,tree in trees.items():
        visitor=Definitions(module);visitor.visit(tree);defs.update(visitor.rows)
        amap=defaultdict(set)
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):
                for a in node.names:amap[a.asname or a.name].add(a.name)
            elif isinstance(node,ast.ImportFrom) and node.module:
                for a in node.names:amap[a.asname or a.name].add(node.module+'.'+a.name)
        aliases[module]=amap
    def resolve(expr, caller):
        module=caller.split('.')[0]
        if isinstance(expr,ast.Name):
            candidates=set(aliases[module].get(expr.id,()))
            prefix=caller.split('.')
            while prefix:
                candidates.add('.'.join([*prefix,expr.id]));prefix.pop()
            return candidates & defs.keys()
        if isinstance(expr,ast.Attribute):
            text=ast.unparse(expr);base,_,tail=text.partition('.')
            candidates={v+'.'+tail for v in aliases[module].get(base,())}
            if base==module:candidates.add(text)
            return candidates & defs.keys()
        return set()
    edges=[]
    graph=defaultdict(set)
    for name,node in defs.items():
        for call in local_nodes(node):
            if not isinstance(call,ast.Call):continue
            for callee in resolve(call.func,name):
                graph[name].add(callee)
                edges.append(dict(caller=name,callee=callee,line=call.lineno,kind='direct_call'))
            for arg in [*call.args,*[kw.value for kw in call.keywords]]:
                for callee in resolve(arg,name):
                    graph[name].add(callee)
                    edges.append(dict(caller=name,callee=callee,line=call.lineno,kind='callback_reference'))
    def reach(roots):
        reached=set()
        todo=deque(r for r in roots if r in defs)
        while todo:
            node=todo.popleft()
            if node in reached:continue
            reached.add(node);todo.extend(graph[node]-reached)
        return reached
    reached={key:reach(roots) for key,roots in ROOTS.items()}
    lab=[]
    for name,node in defs.items():
        for decorator in node.decorator_list:
            if isinstance(decorator,ast.Call) and isinstance(decorator.func,ast.Name) and decorator.func.id=='method':
                try:
                    lab.append(dict(id=ast.literal_eval(decorator.args[0]),function=name,line=node.lineno,
                                    formula=ast.literal_eval(decorator.args[1]),
                                    scope=ast.literal_eval(decorator.args[4]),
                                    reachable_from_ordinary=name in reached['ordinary_dossier']))
                except (ValueError,TypeError,IndexError):
                    pass
    scientific=[]
    for module in SCIENTIFIC_MODULES:
        path=files.get(module)
        functions=sorted(n for n in defs if n.startswith(module+'.'))
        uses=[e for e in edges if e['callee'].startswith(module+'.') and not e['caller'].startswith(module+'.')]
        test_paths=sorted(p.name for p in root.glob('test_*.py') if module in p.read_text(encoding='utf-8'))
        scientific.append(dict(module=module,present=bool(path),file=path.name if path else None,
                               source_sha256=hashlib.sha256(path.read_bytes()).hexdigest() if path else None,
                               description=DESCRIPTIONS.get(module),functions=functions,
                               potential_reachable_functions={key:sorted(set(functions)&values) for key,values in reached.items()},
                               callers=uses,tests=test_paths))
    inventory=[]
    for module,path in files.items():
        functions=sorted(n for n in defs if n.startswith(module+'.'))
        imported=sorted({v.split('.')[0] for names in aliases[module].values() for v in names})
        inventory.append(dict(module=module,file=path.name,source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                              functions=functions,scientific_reviewed=module in SCIENTIFIC_MODULES,
                              quantitative_imports=sorted(set(imported)&{'math','fractions','numpy','scipy','statsmodels','pymc','lifelines','sympy'}),
                              ordinary_reachable_functions=sorted(set(functions)&reached['ordinary_run'])))
    return dict(label=label,repository=str(root),git_head=git_head(root),
                method='Python AST conservative function/callback reachability',
                actual_runtime_calls='not_measured_by_this_static_tool',
                caveats=['Conditional branches may not execute.',
                         'Dynamic imports, getattr, decorators and object method dispatch may escape the graph.',
                         'API reachability does not mean automatic dossier inclusion.',
                         'Tests listed by source reference; test results require a separate execution log.'],
                scanned_modules=len(files),defined_functions=len(defs),module_inventory=inventory,
                entrypoints=ROOTS,
                reachable_function_counts={k:len(v) for k,v in reached.items()},
                scientific_modules=scientific,decision_lab_operators=lab,
                decision_lab_operator_count=len(lab),
                call_edges=sorted(edges,key=lambda v:(v['caller'],v['line'],v['callee'],v['kind'])))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',action='append',required=True,help='label=/absolute/repository')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--runtime-trace',type=Path,help='Optional independently executed workflow_trace.json')
    args=parser.parse_args()
    snapshots=[]
    for value in args.repo:
        label,sep,path=value.partition('=')
        if not sep:parser.error('--repo requires label=/absolute/path')
        root=Path(path).resolve()
        if not root.is_dir():parser.error('repository does not exist: '+str(root))
        snapshots.append(analyze(root,label))
    data=dict(schema='scientific-module-audit/1',read_only_application=True,
              imports_application=False,opens_database=False,snapshots=snapshots)
    if args.runtime_trace:
        trace=json.loads(args.runtime_trace.read_text(encoding='utf-8'))
        observed=trace.get('observed_calls') or []
        source_hashes=trace.get('source_sha256') or {}
        match={}
        for snapshot in snapshots:
            hashes={row['file']:row['source_sha256'] for row in snapshot['module_inventory']}
            match[snapshot['label']]=bool(source_hashes) and all(hashes.get(k)==v for k,v in source_hashes.items())
        data['runtime_evidence']=dict(source_path=str(args.runtime_trace.resolve()),
            trace_sha256=hashlib.sha256(args.runtime_trace.read_bytes()).hexdigest(),
            scope=trace.get('scope'),live_retrieval=trace.get('live_retrieval'),
            clinical_validation=trace.get('clinical_validation'),modes=trace.get('modes'),
            observed_named_functions=[r for r in observed if not r['function'].startswith('<')],
            critical_modules=trace.get('critical_modules'),source_sha256=source_hashes,
            trace_source_hashes_match_snapshot=match,
            interpretation='Observed invocation and export propagation on declared fixtures; not clinical validation.')
    text=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(text,encoding='utf-8')
        print(json.dumps(dict(output=str(args.output),snapshots=[dict(label=s['label'],
            modules=s['scanned_modules'],functions=s['defined_functions'],
            decision_lab_operators=s['decision_lab_operator_count'],
            reachable=s['reachable_function_counts']) for s in snapshots]),ensure_ascii=False))
    else:print(text,end='')

if __name__=='__main__':
    main()
