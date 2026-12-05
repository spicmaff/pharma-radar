"""Bounded local Qwen grammar and persistent E5 candidate proposals."""
from pathlib import Path
from functools import lru_cache
from threading import RLock
import fcntl, hashlib, json, os, selectors, subprocess, sys, tempfile, time, uuid
import semantic_lexicon as lex
_LOCK=RLock();_WORKER=None;_MANIFEST=None;_WORKER_KEY=None
def _hash(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
@lru_cache(maxsize=32)
def _weight_hash(path,size,mtime,ctime=None):
 h=hashlib.sha256()
 with open(path,'rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()
def _embedding_paths():
 root=Path(os.environ.get('RADAR_E5_MODEL','/nonexistent'))
 suffixes={'.json','.safetensors','.bin','.txt','.model','.vocab','.bpe','.tiktoken'}
 paths=[p for p in sorted(root.rglob('*')) if p.is_file() and
        (p.suffix in suffixes or p.name.startswith('LICENSE'))]
 paths.extend([Path(__file__).with_name('semantic_embedding_worker.py'),
               Path(__file__).parent/'biomedical_normalization/retrieval.py'])
 return paths

def _manifest(paths):
 result={}
 for p in paths:
  stat=p.stat();result[str(p)]=_weight_hash(str(p),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
 return result

def model_manifest():
 paths=_embedding_paths()
 runtime=Path(os.environ.get('RADAR_LOCAL_DIR',os.environ.get('RADAR_LOCAL_RUNTIME','/nonexistent')))
 if (runtime/'model.gguf').is_file():paths.append(runtime/'model.gguf')
 paths.append(Path(__file__).with_name('semantic_query_model.mjs'))
 return _manifest(paths)

def _worker_key(python,model):
 # Bind the resident index to its actual interpreter, files and catalogue.
 return _hash([python,str(Path(model).resolve()),_manifest(_embedding_paths()),lex.manifest(),lex.catalog()])

def _stop_worker():
 """Bounded terminate/reap; a still-live child is quarantined, never reused."""
 global _WORKER,_MANIFEST,_WORKER_KEY
 proc=_WORKER;_WORKER=None;_MANIFEST=None;_WORKER_KEY=None
 if proc is None:return True
 try:
  if proc.poll() is None:
   try:proc.terminate()
   except OSError:pass
  try:proc.wait(timeout=.5)
  except subprocess.TimeoutExpired:
   try:proc.kill()
   except OSError:pass
   try:proc.wait(timeout=.5)
   except subprocess.TimeoutExpired:
    _WORKER=proc;return False
  return True
 finally:
  for stream in (proc.stdin,proc.stdout,proc.stderr):
   if stream is not None:
    try:stream.close()
    except (OSError,ValueError):pass

def _checkpoint():
 try:
  import research_jobs;research_jobs.checkpoint()
 except ImportError:pass
def _readline(proc,deadline):
 sel=selectors.DefaultSelector();sel.register(proc.stdout,selectors.EVENT_READ)
 try:
  while time.monotonic()<deadline:
   _checkpoint()
   if sel.select(.25):
    line=proc.stdout.readline()
    if not line:raise RuntimeError('embedding process exited')
    return json.loads(line)
  raise TimeoutError('embedding deadline')
 finally:sel.close()
def _embedding(texts):
 global _WORKER,_MANIFEST,_WORKER_KEY
 python=os.environ.get('RADAR_E5_PYTHON');model=os.environ.get('RADAR_E5_MODEL')
 if not python or not model:return [],dict(status='unavailable',calls=0,reason='local_e5_runtime_not_configured')
 with _LOCK:
  try:
   key=_worker_key(python,model)
   if _WORKER is not None and (_WORKER.poll() is not None or _WORKER_KEY!=key):
    if not _stop_worker():raise RuntimeError('embedding worker cleanup pending')
   if _WORKER is None:
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false')
    _WORKER=subprocess.Popen([python,'-B',str(Path(__file__).with_name('semantic_embedding_worker.py'))],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1,env=env)
    _WORKER_KEY=key
    ready=_readline(_WORKER,time.monotonic()+120)
    if not isinstance(ready,dict) or not ready.get('ready'):raise ValueError('E5 initialization failed')
    _MANIFEST=ready.get('manifest')
   task=uuid.uuid4().hex;_WORKER.stdin.write(json.dumps(dict(id=task,texts=texts),ensure_ascii=False)+'\n');_WORKER.stdin.flush()
   result=_readline(_WORKER,time.monotonic()+30)
   if not isinstance(result,dict) or result.get('id')!=task:raise ValueError('embedding response mismatch')
   if result.get('error'):raise ValueError('embedding request failed')
   return result['results'],dict(status='used',calls=1,batch_size=len(texts),elapsed_ms=result['elapsed_ms'],manifest_hash=_hash(_MANIFEST),identity_decision=False)
  except BaseException:
   _stop_worker()
   raise
def propose(question,entities,unresolved):
 import store
 root=store.DATA/'semantic-cache';root.mkdir(parents=True,exist_ok=True)
 # Bind exactly the inputs used by E5 and the Qwen payload; entities is unused.
 phrases=list(dict.fromkeys(v['text'] for v in unresolved if v.get('reason')=='unmapped_constraint_or_term'))
 texts=[' '.join(phrases)] if phrases and len(' '.join(phrases))<=500 else [v for v in phrases if len(v)<=500][:8]
 qwen_unresolved=[v['text'] for v in unresolved][:16]
 catalog=lex.catalog()
 key=_hash([question,lex.manifest(),catalog,hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            model_manifest(),os.environ.get('RADAR_E5_PYTHON'),texts,qwen_unresolved])
 cache=root/(key+'.json')
 cached=json.loads(cache.read_text()) if cache.exists() else None
 if (cached and cached['usage']['e5']['status'] not in ('failed','unavailable')
     and cached['usage']['qwen']['status'] not in ('failed','busy')):
  usage=dict(delivery='disk_cache',current_calls=0)
  for name in ('e5','qwen'):
   original=cached['usage'][name]
   usage[name]=dict(status='cached',calls=0,input_tokens=0,output_tokens=0,source_usage=original,identity_decision=False)
  return cached['proposals'],usage
 usage=dict(e5=dict(status='not_run',calls=0),qwen=dict(status='not_run',calls=0))
 # Context is compacted by selected spans; the original question remains whole.
 candidates=[]
 try:
  if texts:
   ranks,usage['e5']=_embedding(texts)
   for rank in ranks:
    for row in rank:
     if row['entity_id'] not in [v['entity_id'] for v in candidates]:candidates.append(row)
 except Exception as exc:
  if exc.__class__.__name__ in ('Cancelled','Paused'):raise
  usage['e5']=dict(status='failed',calls=1,reason=type(exc).__name__,
                    inference_performed='unknown',input_tokens=None,output_tokens=None)
 by_id={r['id']:r for r in catalog}
 lexical_fallback=not candidates
 if lexical_fallback:
  from biomedical_normalization.retrieval import LexicalIndex
  index=LexicalIndex([dict(id=r['id'],label=r['label'],aliases=r['aliases']) for r in catalog])
  candidates=index.propose(' '.join(phrases) or question,limit=12)
 public=[dict(concept_id=v['entity_id'],label=by_id[v['entity_id']]['label'],kind=by_id[v['entity_id']]['kind']) for v in candidates[:16] if v['entity_id'] in by_id]
 runtime=Path(os.environ.get('RADAR_LOCAL_DIR',os.environ.get('RADAR_LOCAL_RUNTIME','/nonexistent')))
 proposals=[dict(kind='lexical_candidate' if lexical_fallback else 'e5_candidate',concept_id=v['entity_id'],label=by_id.get(v['entity_id'],{}).get('label',v['entity_id']),score=v.get('score'),accepted=False) for v in candidates[:8]]
 if lexical_fallback:
  for proposal,row in zip(proposals,candidates):proposal['reason']='lexical_fallback:'+row['method']
 if not (runtime/'model.gguf').is_file():usage['qwen']=dict(status='unavailable',calls=0,reason='local_qwen_not_configured')
 else:
  lock_path=Path(os.environ.get('RADAR_MODEL_LOCK',str(store.DATA/'local-model.lock')));lock_path.parent.mkdir(parents=True,exist_ok=True)
  started=time.monotonic();proc=None
  with lock_path.open('a') as lock:
   acquired=False
   while time.monotonic()-started<10:
    _checkpoint()
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);acquired=True;break
    except BlockingIOError:time.sleep(.1)
   if not acquired:usage['qwen']=dict(status='busy',calls=0)
   else:
    try:
     _checkpoint()
     proc=subprocess.Popen(['/usr/bin/node',str(Path(__file__).with_name('semantic_query_model.mjs'))],cwd=runtime,
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
     payload=json.dumps(dict(question=question,candidates=public,unresolved=qwen_unresolved),ensure_ascii=False)
     proc.stdin.write(payload);proc.stdin.close()
     while proc.poll() is None:
      _checkpoint()
      if time.monotonic()-started>90:raise TimeoutError('Qwen budget deadline')
      time.sleep(.1)
     out=proc.stdout.read()
     if proc.returncode:raise ValueError('Qwen grammar/inference failed')
     reply=json.loads(out);usage['qwen']=dict(status='used',calls=1,manifest_hash=_hash(model_manifest()),elapsed_ms=round((time.monotonic()-started)*1000),**reply['usage'])
     allowed={v['concept_id'] for v in public}
     for row in reply['output']['suggestions']:
      if row['concept_id'] not in allowed or not row['source_text'] or row['source_text'] not in question:continue
      # Search candidates only. A model cannot delete or override source constraints.
      proposals.append(dict(kind='qwen_grounded_candidate',**row,accepted=False))
    except BaseException as exc:
     if proc is not None and proc.poll() is None:proc.terminate()
     if exc.__class__.__name__ in ('Cancelled','Paused'):raise
     usage['qwen']=dict(status='failed',calls=1,elapsed_ms=round((time.monotonic()-started)*1000),reason=type(exc).__name__,input_tokens=None,output_tokens=None)
    finally:fcntl.flock(lock,fcntl.LOCK_UN)
 if (usage['qwen']['status']=='used' or usage['e5']['status']=='used') and usage['qwen']['status'] not in ('failed','busy'):
  fd,name=tempfile.mkstemp(prefix=cache.stem+'.',suffix='.tmp',dir=root);tmp=Path(name)
  try:
   with os.fdopen(fd,'w',encoding='utf-8') as stream:
    json.dump(dict(proposals=proposals,usage=usage),stream,ensure_ascii=False)
   tmp.replace(cache)
  finally:tmp.unlink(missing_ok=True)
 return proposals,usage
