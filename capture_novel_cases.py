"""Run explicitly from a new private directory; no automatic updates at read time."""
import datetime, hashlib, json, time, urllib.parse, urllib.request
from pathlib import Path
NCTS=('NCT04305496','NCT02348216','NCT02142738','NCT03574597','NCT00991029')
FIELDS='NCTId,BriefTitle,OverallStatus,Phase,InterventionName,InterventionType,ArmGroupLabel,ArmGroupInterventionName,LastUpdatePostDate,StudyFirstPostDate,Condition'
def capture(nct):
    if nct not in NCTS:raise ValueError(nct)
    url="https://clinicaltrials.gov/api/v2/studies/"+nct+"?"+urllib.parse.urlencode(dict(fields=FIELDS+(',ArmGroupDescription' if nct=='NCT00991029' else '')))
    req=urllib.request.Request(url,headers={'User-Agent':'PharmaRadarPilot/1.0 (public clinical evidence research)','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=16) as r:
        if r.status!=200 or r.url!=url or r.headers.get_content_type()!="application/json":raise ValueError("Unexpected registry response")
        raw=r.read(128001)
    if len(raw)>128000:raise ValueError("Registry response too long")
    body=raw.decode('utf-8')
    d=json.loads(body)['protocolSection']
    if d['identificationModule']['nctId']!=nct:raise ValueError("NCT mismatch")
    if 'contactsLocationsModule' in d:raise ValueError('Unexpected contact data')
    return dict(captured=datetime.datetime.now(datetime.timezone.utc).isoformat(),api=url,raw=body,sha256=hashlib.sha256(raw).hexdigest())
if __name__=='__main__':
    for nct in NCTS:
        path=Path(nct+'.json')
        if path.exists():raise FileExistsError('Use a separate empty output folder for a new snapshot')
        try:
            val=capture(nct)
            with path.open('x') as f:json.dump(val,f)
            print(nct,len(val['raw']),val['sha256'],flush=True)
        except Exception as exc:print(nct,repr(exc),flush=True)
        time.sleep(.5)
    data=[json.loads(Path(n+'.json').read_text()) for n in NCTS]
    with Path('novel_cases.json').open('x') as f:json.dump(data,f,ensure_ascii=False,indent=2)
