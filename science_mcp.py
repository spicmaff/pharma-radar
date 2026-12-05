"""Opt-in scientific MCP profile on loopback. Calculation inputs belong to the caller."""
import os
import re
from typing import Any
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from clinical_space import cohort_analysis
from economics_ext import economic_case,portfolio_case
from decision_lab import execute,catalogue
from catalog import CATALOG
from science_api import clinical_view,method_records

server=FastMCP('Pharma Radar Science',host='127.0.0.1',port=int(os.environ.get('RADAR_SCIENCE_MCP_PORT','8928')),stateless_http=True,json_response=True)
READ=ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=False)
@server.tool(annotations=READ)
def get_clinical_profile(asset_id:str,as_of:str|None=None)->dict:
    """Read an archived public trial profile or curated dossier. An optional ISO cutoff uses local capture time.
    Registered plans, protocols and observed treatment effects are separate. No company or reviewer records are returned."""
    aid=asset_id.lower()
    if aid not in CATALOG and not re.fullmatch(r'nct[0-9]{8}',aid):
        raise ValueError('Expected a public trial identifier or a known public dossier')
    try:
        data=clinical_view(aid,{'as_of':as_of} if as_of else {})
    except KeyError:
        return {'asset_id':aid,'status':'source_unavailable','observations':[]}
    from export_rights import denied_hashes
    if denied_hashes().intersection(s['hash'] for s in data.get('archived_sources',[])):
        return {'asset_id':aid,'status':'withheld','observations':[]}
    keys=('asset_id','name','study_id','status','as_of','kind','scope','observations','unknowns','replay_eligible','archived_sources',
          'planned_outcomes','protocol_facts','arms','semantic_binding','approval_status')
    answer={k:data[k] for k in keys if k in data}
    if data.get('kind')=='registry_protocol':
        answer['registered_eligibility']=data.get('eligibility',{}).get('structured_rules',[])
    return answer
@server.tool(annotations=READ)
def bound_clinical_cohort(total:int,tested:int,positive:int,assume_perfect_assay:bool=False)->dict:
    """Identify bounds on positive patients among all eligible persons with incomplete testing."""
    return cohort_analysis(dict(total=total,tested=tested,positive=positive,perfect_test=assume_perfect_assay))
@server.tool(annotations=READ)
def calculate_calendar_case(inputs:dict[str,Any])->dict:
    """Calculate an explicitly supplied illustrative cohort, market and finance scenario, using cases A, B and C."""
    result=economic_case(inputs)
    return {k:result[k] for k in ('case_id','scenario','summary','identification','assumptions','units','monthly','ledger','status','finance_basis','missing_finance_inputs','price_trace','ledger_preset') if k in result}
@server.tool(annotations=READ)
def compare_feasible_portfolios(inputs:dict[str,Any])->dict:
    """Compare explicitly supplied projects subject to resource and exclusivity constraints, with feasible alternatives."""
    result=portfolio_case(inputs)
    return {k:result[k] for k in ('selected','value','capacity','used','frontier','alternatives','status','summary','units','assumptions','optimality','policy','frontier_definition') if k in result}
@server.tool(annotations=READ)
def evaluate_decision_method(method_id:str,inputs:dict[str,Any])->dict:
    """Evaluate a registered decision method on supplied inputs. Inapplicable or incomplete inputs return an explicit abstention."""
    result=execute(method_id,inputs)
    return {k:result[k] for k in ('id','status','result','reason','warnings','scope','units','version','input_basis','method_status','registry_ref','formula') if k in result}
@server.tool(annotations=READ)
def describe_decision_methods(method_id:str|None=None)->dict:
    """List supported scientific operators, or get one method's formula, units, schema, illustrative inputs and limits."""
    methods=catalogue(method_records())
    if method_id is None:
        return {'total':len(methods),'methods':[{k:v.get(k) for k in ('id','name','domain','status','coverage')} for v in methods]}
    rec=next((v for v in methods if v['id']==method_id),None)
    if not rec:
        return {'id':method_id,'status':'unknown_method'}
    return {k:rec[k] for k in ('id','name','status','scope','formula','units','inputs','outputs','example','limits','tolerance','coverage','input_schema','result_schema','response_schema','variants','examples') if k in rec}
@server.tool(annotations=READ)
def search_archived_trials(query:str="",site_country:str="",phase:str="",as_of:str|None=None,limit:int=20)->dict:
    """Search the locally archived public ClinicalTrials.gov study metadata by ID, title, condition or intervention. Site country is exact; phase is a registry code. An ISO cutoff uses local capture time; results carry version digests."""
    from public_research_tools import archived_trials
    return archived_trials(query,site_country,phase,as_of,limit)


@server.tool(annotations=READ)
def get_validation_results(criterion_id:str|None=None)->dict:
    """Read bounded counts from the installed release's qualification and benchmark artifacts, with SHA-256 and limitations. Optionally request one AT- criterion."""
    from public_research_tools import validation_results
    return validation_results(criterion_id)


@server.tool(annotations=READ)
def project_price_calendar(register:dict[str,Any],scenario:dict[str,Any],sku:str,use_constant_price:bool=False)->dict:
    """Project supplied gross-to-net manufacturer records into calendar revenue for one SKU. Supply only non-sensitive illustrative or public inputs. Different price and model years require an explicit constant nominal price assumption."""
    from public_research_tools import price_calendar
    return price_calendar(register,scenario,sku,use_constant_price)


if __name__=='__main__':server.run(transport='streamable-http')

