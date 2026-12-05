import re
from typing import Literal
from mcp.types import ToolAnnotations
from models import Portfolio,optimize
from research import REG,FIELDS,get

def public_trial(row):
    p=row['protocolSection'];i=p['identificationModule'];s=p.get('statusModule',{})
    return dict(nct=i['nctId'],title=i.get('briefTitle'),url='https://clinicaltrials.gov/study/'+i['nctId'],phase=p.get('designModule',{}).get('phases',[]),status=s.get('overallStatus'),updated=s.get('lastUpdatePostDateStruct',{}).get('date'),countries=sorted({x['country'] for x in p.get('contactsLocationsModule',{}).get('locations',[]) if x.get('country')}),endpoints=[x.get('measure') for x in p.get('outcomesModule',{}).get('primaryOutcomes',[])])
def register(mcp):
    external=ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=True)
    local=ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=False)
    @mcp.tool(annotations=external)
    def search_public_trials(public_query:str,region:Literal['','China','Japan','United States','Russian Federation']='',limit:int=5)->dict:
        """Send an explicitly public search phrase and optional region to ClinicalTrials.gov. Return up to 12 studies. Keep private commercial assumptions out of the public query."""
        if not 2<=len(public_query.strip())<=130 or not 1<=limit<=12:raise ValueError('Search length 2–130, limit 1–12')
        params={'query.term':public_query,'fields':FIELDS,'pageSize':limit,'sort':'LastUpdatePostDate:desc'}
        if region:params['query.locn']=region
        result=get(REG,params).json()
        return dict(studies=[public_trial(x) for x in result.get('studies',[])],more=bool(result.get('nextPageToken')))
    @mcp.tool(annotations=external)
    def get_public_trial(nct_id:str)->dict:
        """Retrieve the current public ClinicalTrials.gov record using its NCT identifier."""
        if not re.fullmatch(r'NCT[0-9]{8}',nct_id):raise ValueError('Expected NCT plus eight digits')
        return public_trial(get(REG+'/'+nct_id,{'fields':FIELDS}).json())
    @mcp.tool(annotations=local)
    def calculate_portfolio(assumptions:Portfolio)->dict:
        """Optimize an explicitly supplied portfolio with up to 16 projects. Does not read or save the local portfolio."""
        return optimize(assumptions.model_dump())
