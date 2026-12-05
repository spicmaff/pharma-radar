"""Per-request execution telemetry. No narrative simulation or model calls."""
import threading,time,json,contextvars,functools,logging
from contextlib import contextmanager
from collections import OrderedDict
from copy import deepcopy
import store
ctx=contextvars.ContextVar('relay',default=None)
lock=threading.RLock()
runs=OrderedDict()
def clock():return int(time.time()*1000)
def begin(i,mode):
    with lock:
        if i not in runs or runs[i]['finished']:
            runs[i]=dict(id=i,mode=mode,started=clock(),finished=None,state='running',nodes={},signals=[],total=None,executor='python',schema='relay/2')
        for k in list(runs):
            if len(runs)<=24:break
            if runs[k]['finished']:runs.pop(k)
    ctx.set(i)
def node(r,k):
    return r['nodes'].setdefault(k,dict(done=0,miss=0,skip=0,busy=0,ms=0,history=[],active={}))
def total(n):
    with lock:
        if ctx.get() in runs:runs[ctx.get()]['total']=n
def say(k,msg):
    with lock:
        r=runs.get(ctx.get())
        if not r or r['finished']:return
        s=r['signals'];t=clock()
        if len(s)>=2 or s and (t-s[-1]['at']<55000 or s[0]['text']==msg):return
        s.append(dict(node=k,text=msg,at=t))
def skip(*keys):
    with lock:
        r=runs.get(ctx.get())
        if r and not r['finished']:
            for k in keys:node(r,k)['skip']+=1
@contextmanager
def step(k,name):
    tid=str(threading.get_ident());t=clock()
    with lock:
        r=runs.get(ctx.get())
        if r and not r['finished']:
            n=node(r,k);n['active'][tid]=str(name)[:90];n['busy']=len(n['active']);n.setdefault('first',t)
        else:n=None
    state={'miss':False}
    try:yield state
    except Exception:
        state['miss']=True
        raise
    finally:
        if n is not None:
            with lock:
                now=clock();n['active'].pop(tid,None);n['busy']=len(n['active'])
                n['done']+=1;n['miss']+=int(state['miss']);n['last']=now;n['ms']+=max(0,now-t)
                result=state.get('result') or ('unavailable' if state['miss'] else 'ok')
                counts=n.setdefault('outcomes',{})
                counts[result]=counts.get(result,0)+1
                entry=dict(name=str(name)[:90],at=now,miss=state['miss'],status=result)
                if state.get('delivery'):
                    entry['delivery']=state['delivery']
                    deliveries=n.setdefault('deliveries',{})
                    deliveries[entry['delivery']]=deliveries.get(entry['delivery'],0)+1
                n['history']=[entry]+n['history'][:3]
def call(k,name,fn,*args,**kwargs):
    import research_jobs
    research_jobs.checkpoint()
    with step(k,name) as s:
        v=fn(*args,**kwargs)
        if isinstance(v,dict):
            status=v.get('status')
            if isinstance(status,str):s['result']=status
            if 'delivery' in v:s['delivery']=v['delivery']
            s['miss']=bool(v.get('error') or status in ('invalid','unresolved_identity','unavailable','error','partial','registry_only') or v.get('available') is False)
            if k=='batch':
                states={entry.get('status') for entry in v.values() if isinstance(entry,dict)}
                incomplete=states & {'invalid','unresolved_identity','unavailable','error','partial','registry_only'}
                if incomplete:
                    s['miss']=True
                    s['result']='unavailable' if states<={'unavailable','error'} else 'partial'
        if isinstance(v,tuple) and len(v)==2 and isinstance(v[1],dict):s['miss']=bool(v[1].get('failed') or v[1].get('truncated'))
        if s['miss'] and k in ('jp','cn','us','eu','ru'):say(k,'Охват неполный. Проверьте источник.')
        if k=='verify' and isinstance(v,dict) and v.get('status')=='conflict':say(k,'Есть противоречие в досье.')
        return v
def wrap(fn):
    c=contextvars.copy_context()
    return functools.partial(c.run,fn)
def finish(i,status):
    with lock:
        r=runs.get(i)
        if not r or r['finished']:return
        r.update(finished=clock(),state=status)
        snapshot=deepcopy(r)
    try:
        import decision_hub as h
        h.save(store.DATA/'relay15'/(i+'.json'),snapshot)
    except Exception:logging.exception('Unable to persist telemetry')
def read(i):
    import query_engine as q
    q.path(i)
    with lock:
        if i in runs:return deepcopy(runs[i])
    f=store.DATA/'relay15'/(i+'.json')
    if f.exists():return json.loads(f.read_text())
    return dict(state='absent')
