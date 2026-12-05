"""Bounded real ordinary-query Qwen/E5 receipt; no medical quality claim."""
from pathlib import Path
import argparse,json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import semantic_models,store,query_engine
from checks.integration_validation.runtime_audit import ExecutionObserver

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--out',required=True);a=ap.parse_args()
 q='Найди исследования средств, подавляющих сигнальную передачу через тирозинкиназу Брутона, в США за последние 30 дней.'
 store.init();started=time.monotonic();observer=ExecutionObserver(Path(__file__).resolve().parents[1])
 def ordinary():
  submission=query_engine.dispatch('submit',dict(question=q,speed='fast'))
  deadline=time.monotonic()+180
  while time.monotonic()<deadline:
   result=query_engine.read(submission['id'])
   if result.get('state') in ('done','error','cancelled'):return result
   time.sleep(.1)
  query_engine.dispatch('cancel',{'id':submission['id']})
  raise TimeoutError('bounded ordinary compiler integration deadline')
 with observer:
  first_run=ordinary();second_run=ordinary()
 first=first_run['semantic_query'];second=second_run['semantic_query']
 usage=observer.report(['compiler','model_bridge'])
 result=dict(schema='actual-local-semantic-model-check/2',question=q,first=first,repeat=second,
             first_query=first_run,repeat_query=second_run,execution_observer=usage,
             elapsed_seconds=round(time.monotonic()-started,3),weights=semantic_models.model_manifest(),
             actual_qwen_used=first['model_usage']['qwen']['status']=='used',actual_e5_used=first['model_usage']['e5']['status']=='used',
             repeat_zero_current_calls=second['model_usage'].get('current_calls')==0 and second['model_usage']['qwen']['calls']==0,
             original_constraints_preserved=first['question']==q and first['constraints']==second['constraints'],
             blocked_without_retrieval=first['status']=='needs_clarification' and not first_run.get('integration_research') and not first_run.get('items'),
             quality_scope='Ordinary submit/read execution, local inference, strict output grammar, proposal provenance and exact-cache behavior only. Ambiguous mappings remain review-only.')
 out=Path(a.out);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({k:v for k,v in result.items() if k not in ('first','repeat','first_query','repeat_query','execution_observer','weights','question')},ensure_ascii=False))
 print(json.dumps(first['model_usage'],ensure_ascii=False));print('proposals',len(first['proposals']))
 if not all(result[k] for k in ('actual_qwen_used','actual_e5_used','repeat_zero_current_calls','original_constraints_preserved','blocked_without_retrieval')) or not usage['valid']:raise SystemExit(1)
if __name__=='__main__':main()
