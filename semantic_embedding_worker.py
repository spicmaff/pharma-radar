"""Persistent CPU E5 worker. JSON lines; versioned local weights only."""
import json,os,sys,time
from pathlib import Path
# Explicit trusted code root also works when PYTHONSAFEPATH omits script paths.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from biomedical_normalization.retrieval import LocalEmbeddingIndex
import semantic_lexicon
def main():
 rows=[dict(id=r['id'],label=r['label'],aliases=r['aliases']) for r in semantic_lexicon.catalog()]
 started=time.monotonic()
 index=LocalEmbeddingIndex(os.environ['RADAR_E5_MODEL'],rows,family='multilingual_e5',max_length=192,batch_size=16,threads=2)
 print(json.dumps(dict(ready=True,manifest=index.manifest,load_ms=round((time.monotonic()-started)*1000))),flush=True)
 for line in sys.stdin:
  task=None
  try:
   req=json.loads(line);task=req.get('id') if isinstance(req,dict) else None;texts=req['texts']
   if not isinstance(texts,list) or len(texts)>8 or any(not isinstance(t,str) or len(t)>500 for t in texts):raise ValueError('query batch budget')
   started=time.monotonic()
   results=[index.propose(t,limit=8) for t in texts]
   print(json.dumps(dict(id=task,results=results,elapsed_ms=round((time.monotonic()-started)*1000))),flush=True)
  except Exception as e:print(json.dumps(dict(id=task,error=type(e).__name__,reason=str(e)[:160])),flush=True)
if __name__=='__main__':main()
