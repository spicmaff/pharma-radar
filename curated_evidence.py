"""Current, source-qualified projections for curated dossiers and public delivery."""
import json
import re

import evidence_chain as chain
import store
from catalog import CATALOG, DOCS
from lineage_rebuild import _snapshot_bytes


def current_source(c, aid, url, at, provider, *, allowed_hashes=None, denied=()):
    """Select the latest observation first. A failed current version blocks fallback."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_source_state'").fetchone():
        return None
    visits=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_visit'").fetchone()
    seen="MAX(o.captured,COALESCE((SELECT MAX(v.at) FROM discovery_visit v WHERE v.observation_id=o.id AND v.at<=?),o.captured))" if visits else "o.captured"
    args=(at,aid,url,at) if visits else (aid,url,at)
    row=c.execute(f"""SELECT o.id,o.asset,o.hash,o.url,o.captured,o.source,s.mime,s.rowid snapshot_id,{seen} last_seen
                    FROM observation o LEFT JOIN snapshot s ON s.hash=o.hash
                    WHERE o.asset=? AND o.url=? AND o.captured<=? ORDER BY last_seen DESC,o.id DESC LIMIT 1""",args).fetchone()
    if not row or row['source']!=provider or row['hash'] in denied or (allowed_hashes is not None and row['hash'] not in allowed_hashes):
        return None
    if chain.source_status(c,row['id'],at)!='archived':
        return None
    try:valid,body=_snapshot_bytes(c,row)
    except (ValueError,TypeError):return None
    return dict(row,body=body) if valid else None


def public_source(row,locator):
    return dict(url=row['url'],hash=row['hash'],source=row['source'],captured=row['captured'],locator=locator)


def projected_claims(c,aid,claims,at,denied=()):
    from regulators import DOCS as supplemental
    providers=dict(DOCS)
    providers.update({d[2]:d[1] for d in supplemental if d[0]==aid})
    pins=store.curated_source_manifest().get(aid,[])
    admitted=[];sources={}
    for claim in claims:
        digest=store.sha(store.dump(claim).encode());url=claim.get('url')
        hashes={p['source_hash'] for p in pins if p['url']==url and p['statement_hash']==digest}
        if not hashes or url not in providers:continue
        row=current_source(c,aid,url,at,providers[url],allowed_hashes=hashes,denied=denied)
        if row:
            admitted.append(dict(claim,verified=True,snapshot_available=True,source_hash=row['hash'],verification_basis='pinned_curated_statement'))
            sources[url]=public_source(row,claim['locator'])
    return admitted,sources


def current_trial(c,trial,at,denied=()):
    nct=trial['nct']
    if not isinstance(nct,str) or not re.fullmatch(r'NCT[0-9]{8}',nct):return None
    url='https://clinicaltrials.gov/study/'+nct
    row=current_source(c,trial['asset'],url,at,'ClinicalTrials.gov',denied=denied)
    stored=c.execute("SELECT snapshot_id FROM study WHERE asset=? AND nct=?",(trial['asset'],nct)).fetchone()
    if not row or not stored or row['id']!=stored[0] or row['mime']!='application/json' or not chain.trusted_facts(row):return None
    try:
        p=json.loads(row['body'])['protocolSection'];status=p['statusModule']
        name=p['identificationModule'].get('briefTitle',nct)
        phase=' / '.join(p.get('designModule',{}).get('phases',[])) or 'N/A'
        countries=sorted({l['country'] for l in p.get('contactsLocationsModule',{}).get('locations',[]) if l.get('country')})
    except (KeyError,TypeError,ValueError,AttributeError):return None
    result=dict(nct=nct,asset=trial['asset'],snapshot_id=row['id'],name=name,phase=phase,status=status['overallStatus'],
                update_date=status['lastUpdatePostDateStruct']['date'],countries=countries)
    return result,public_source(row,nct)


def project_dossier(c,data,at):
    if data['id'] not in CATALOG:return data
    evidence,_=projected_claims(c,data['id'],data.get('claims',[]),at)
    data=dict(data,evidence=evidence,claims=evidence)
    for field in ('studies','related_studies'):
        if field in data:
            data[field]=[out[0] for trial in data[field] if (out:=current_trial(c,trial,at))]
    return data


def public_evidence(c,aid,denied,at):
    """Publish catalog identities, pinned documents and scoped registry projections."""
    from discovery_ext import NATIONAL_DOCS,PIVOTAL
    if aid not in CATALOG:raise ValueError('Unknown public asset')
    asset=c.execute("SELECT payload FROM asset WHERE id=?",(aid,)).fetchone()
    if not asset:raise KeyError('Досье не найдено')
    evidence,sources=projected_claims(c,aid,json.loads(asset[0]).get('claims',[]),at,denied)
    studies=[]
    for trial in c.execute("SELECT * FROM study WHERE asset=? ORDER BY nct",(aid,)):
        result=current_trial(c,trial,at,denied)
        if result:
            record,src=result;sources[src['url']]=src
            studies.append({k:record[k] for k in ('nct','phase','status','update_date','countries')})
    paper=PIVOTAL[aid];url='https://pubmed.ncbi.nlm.nih.gov/'+paper['pmid']+'/'
    row=current_source(c,aid,url,at,'PubMed',denied=denied)
    if row and row['mime']=='application/json':
        try:meta=json.loads(row['body'])
        except (ValueError,TypeError):meta={}
        if (isinstance(meta,dict) and meta.get('schema')=='pubmed.bibliography.v1' and meta.get('asset')==aid
            and meta.get('pmid')==paper['pmid'] and meta.get('nct')==paper['nct'] and not meta.get('notices')
            and isinstance(meta.get('trial_accessions'),list) and paper['nct'] in meta['trial_accessions']
            and isinstance(meta.get('doi'),str) and meta['doi'].casefold()==paper['doi'].casefold()):
            sources[url]=public_source(row,f"PMID {paper['pmid']}; DOI {paper['doi']}; ClinicalTrials.gov accession {paper['nct']}")
    for doc in NATIONAL_DOCS.values():
        if doc['asset']!=aid:continue
        digest=store.sha(store.dump(dict(doc,schema='regulator.action.v1')).encode())
        row=current_source(c,aid,doc['url'],at,doc['source'],allowed_hashes={digest},denied=denied)
        if row:sources[doc['url']]=public_source(row,doc['locator'])
    out=dict(name=CATALOG[aid]['name'],indication=CATALOG[aid]['indication'],evidence=evidence,
             sources=sorted(sources.values(),key=lambda r:(r['captured'],r['url']),reverse=True),studies=studies)
    if not sources and denied and any(r[0] in denied for r in c.execute("SELECT hash FROM observation WHERE asset=?",(aid,))):
        return dict(name=out['name'],export_status='withheld',evidence=[],sources=[],studies=[])
    return out
