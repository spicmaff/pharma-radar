"""Fetch a version-pinned public NLM descriptor snapshot; never mutate production."""
from pathlib import Path
import argparse, datetime, gzip, hashlib, json, urllib.request, xml.etree.ElementTree as ET
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',required=True);ap.add_argument('--raw',required=True)
    a=ap.parse_args(); raw=Path(a.raw);out=Path(a.out);raw.parent.mkdir(parents=True,exist_ok=True);out.parent.mkdir(parents=True,exist_ok=True)
    url='https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/desc2026.gz'
    if not raw.exists():
        req=urllib.request.Request(url,headers={'User-Agent':'PharmaRadarResearch/1.0'})
        with urllib.request.urlopen(req,timeout=60) as response:
            data=response.read(80000000)
        if len(data)>=80000000:raise ValueError('snapshot size budget exceeded')
        gzip.decompress(data)
        raw.write_bytes(data)
    rows=[]
    with gzip.open(raw,'rb') as f:
        for _,el in ET.iterparse(f,events=('end',)):
            if el.tag!='DescriptorRecord':continue
            ui=el.findtext('DescriptorUI'); label=el.findtext('DescriptorName/String')
            trees=[v.text for v in el.findall('TreeNumberList/TreeNumber')]
            aliases=sorted({v.text for v in el.findall('ConceptList/Concept/TermList/Term/String') if v.text})
            kind='disease' if any(t.startswith('C') for t in trees) else 'pharmacological_class' if any(t.startswith('D27') for t in trees) else 'biomedical_concept'
            actions=[dict(id='MESH:'+v.findtext('DescriptorUI'),label=v.findtext('DescriptorName/String')) for v in el.findall('PharmacologicalActionList/PharmacologicalAction/DescriptorReferredTo') if v.findtext('DescriptorUI')]
            rows.append(dict(id='MESH:'+ui,label=label,aliases=aliases,trees=trees,kind=kind,pharmacological_actions=actions))
            el.clear()
    payload=dict(schema='semantic-ontology/1',provider='NLM MeSH',version='2026',source_url=url,
                 captured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 raw_sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),records=rows,
                 purpose='Query concept linking; no product identity or clinical claim acceptance')
    encoded=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    with out.open('wb') as f:
        with gzip.GzipFile(filename='',mode='wb',fileobj=f,mtime=0) as g:g.write(encoded)
    print(json.dumps({k:v for k,v in payload.items() if k!='records'},indent=2));print('records',len(rows),'derived_sha256',hashlib.sha256(out.read_bytes()).hexdigest())
if __name__=='__main__':main()
