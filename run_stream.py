"""Resumable read-only research event stream. Cursors are row IDs, never budget units."""
import asyncio
import json
from time import monotonic
import run_core
from store import db

TERMINAL=frozenset(run_core.TERMINAL)

def page(rid,after,limit=96):
    if type(after) is not int or after<0 or after>=2**63:raise ValueError('Некорректный курсор журнала')
    if not 1<=limit<=500:raise ValueError('Некорректный предел выдачи')
    with db() as c:
        c.execute('BEGIN')
        run=c.execute('SELECT status,version FROM rk_run WHERE id=?',(rid,)).fetchone()
        if not run:raise KeyError('Исследование не найдено')
        last=c.execute('SELECT COALESCE(MAX(seq),0) FROM rk_event WHERE run_id=?',(rid,)).fetchone()[0]
        if after and not c.execute('SELECT 1 FROM rk_event WHERE run_id=? AND seq=?',(rid,after)).fetchone():
            return dict(reset=True,status=run['status'],version=run['version'],last=last,events=[])
        return dict(reset=False,status=run['status'],version=run['version'],last=last,events=run_core._events(c,rid,after,limit))

def frame(event,data,seq=None):
    return (('id: '+str(seq)+'\n') if seq is not None else '')+'event: '+event+'\ndata: '+json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n\n'

async def stream(request,rid,after,first):
    batch=first;deadline=monotonic()+20
    # Finite connection windows rerun the ordinary authentication guard on resumption.
    yield 'retry: 1500\n\n'
    while monotonic()<deadline and not await request.is_disconnected():
        if batch['reset']:
            yield frame('resync',{'last_seq':batch['last'],'version':batch['version'],'reason':'cursor_outside_run'})
            return
        for item in batch['events']:
            after=item['seq']
            yield frame('journal',item,after)
        if after>=batch['last']:
            yield frame('checkpoint',{'version':batch['version'],'last_seq':after,'status':batch['status']})
            if batch['status'] in TERMINAL:return
            await asyncio.sleep(1.5)
        batch=await asyncio.to_thread(page,rid,after)
