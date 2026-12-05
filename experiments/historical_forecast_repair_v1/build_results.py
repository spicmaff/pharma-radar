"""Join measured product receipts to already exposed regression annotations.

This is an evaluator/reporting step. Never import it into a participant worker.
Independent holdout annotations must be supplied only after output freeze.
"""
import argparse
import csv
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path

def load(path):return json.loads(Path(path).read_text())
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
ACTION_LABELS={
    'license_and_collaborate':'Лицензирование и совместная разработка',
    'license_ex_us_marketing_rights':'Лицензирование прав за пределами США',
    'sign_copromotion_agreement':'Соглашение о совместном продвижении',
    'sign_definitive_whole_company_acquisition_agreement':'Соглашение о приобретении компании',
    'withdraw_from_market':'Вывод препарата с рынка',
    'announce_market_withdrawal':'Объявление о выводе с рынка',
    'discontinue_us_sales':'Прекращение продаж в США',
    'voluntary_worldwide_withdrawal':'Добровольный вывод с мирового рынка',
    'stop_all_trials_and_discontinue_development':'Остановка исследований и разработки',
    'exit_product':'Прекращение работы с продуктом',
    'resume_US_commercial_availability_with_risk_management':'Возобновление продаж с управлением риском',
    'begin_US_commercial_shipments':'Начало поставок в США',
    'exercise_ex_US_license_option':'Реализация лицензионного опциона вне США',
    'submit_US_NDA':'Подача заявки NDA в США',
    'discontinue_all_clinical_development':'Прекращение клинической разработки',
}
def save(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n')

def measured_run(doc,track):
    v=doc[track];calcs=[x for c in v.get('cards',[]) for x in c.get('calculations',[])]
    # Clinical contract uses status=calculated for an executed calculation. A saved
    # refused record or a callable invocation is not a successful calculation.
    successful=sum(x.get('status')=='calculated' and isinstance(x.get('result'),dict)
                   and x['result'].get('status')=='calculated' for x in calcs)
    evidence=[]
    for c in v.get('cards',[]):
        for calc in c.get('calculations',[]):
            evidence.append({'id':calc.get('id') or calc.get('operation'),'label':calc.get('operation'),
                'status':calc.get('status'),'value':calc.get('result'),
                'detail':calc.get('reason') or 'Буквальное наблюдение; клиническая польза отдельно не установлена.',
                'source_ids':calc.get('input_claim_ids') or [],'sha256':None})
    reading=v.get('reading_context') or next((c.get('reading_context') for c in v.get('cards',[]) if c.get('reading_context')), {})
    for s in reading.get('sources',[]):
        evidence.append({'id':s.get('pmid'),'label':s.get('title'),'status':'effect_admitted' if s.get('effect_admitted') else 'reading_context_only',
            'value':None,'detail':'Текст доступен для чтения. Запись сама по себе не доказывает эффект или решение компании.',
            'source_ids':['PMID:'+str(s.get('pmid'))],'sha256':s.get('snapshot_sha256')})
    holds=[]
    for h in v.get('held_sources',[]):
        failed=[str(c.get('kind'))+':'+str(c.get('value')) for c in (h.get('verdict') or {}).get('checks',[]) if not c.get('passed')]
        holds.append(str(h.get('pmid',''))+' · '+str(h.get('reason',''))+(' · '+', '.join(failed) if failed else ''))
    return {'run_id':doc['run_id'],'track':'original' if track=='original_question' else 'source_probe',
        'status':v['status'],'scope_admitted':(v.get('compile') or {}).get('status')=='admitted',
        'dossiers':v.get('card_count'),'calculations':len(calcs),'successful_calculations':successful,
        'calculation_holds':len(calcs)-successful,'prediction':v.get('corporate_forecast'),
        'forecast_status':(v.get('decision_forecast') or {}).get('status') or v.get('forecast_reason'),
        'wall_seconds':v.get('wall_seconds'),'model_calls':v.get('model_boundary_calls'),
        'tokens':0 if doc.get('models_disabled') is True and v.get('model_boundary_calls')==0 else None,
        'network_requests':doc.get('network_attempts'),'input_sha256':doc['input_sha256'],
        'evidence':evidence,'receipts':[{'label':'Измеренный product-result.json','path':doc.get('_relative_path'),
            'sha256':doc.get('_file_sha256')}],
        'notes':list(v.get('blocked_reasons') or [])+holds,
        'actual_calls':v.get('actual_calls',{}),'accepted_sources':v.get('accepted_sources'),
        'source_count':v.get('source_count'),'claim_count':v.get('claim_count'),
        'reading_source_count':len(reading.get('sources',[])),
        'error':v.get('error')}

def case_row(metadata,packet,documents,cohort_id):
    pmids={pmid:s for s in packet.get('xml_sources',[]) for pmid in s['pmids']}
    inputs=[];outcomes=[]
    for source in metadata.get('sources',[]):
        pmid=source['url'].rstrip('/').rsplit('/',1)[-1] if 'pubmed.' in source.get('url','') else None
        raw=pmids.get(pmid,{})
        row={'id':source['id'],'title':source.get('title'),'url':source.get('url'),
            'published_at':source.get('date_upper') or source.get('date'),
            'captured_at':raw.get('captured_at'),'sha256':raw.get('sha256'),
            'historical_snapshot_verified':False}
        (inputs if source.get('role')=='input' else outcomes).append(row)
    actual=metadata.get('actual') or {}
    return {'id':metadata['id'],'cohort_id':cohort_id,'company':metadata.get('company'),
        'asset':metadata.get('asset') or packet.get('historical_name'),
        'indication':metadata.get('indication'),'cutoff':packet['cutoff'],
        'question':packet['question'],'source_probe_question':packet['source_probe_question'],
        'inputs':inputs,'outcome':{'action':actual.get('action'),'qualified':actual.get('action') in ('advance','stop'),
            'date':actual.get('date'),'date_start':actual.get('date_start'),'date_end':actual.get('date_end'),
            'label':ACTION_LABELS.get(actual.get('type'),actual.get('type')),'original_action_type':actual.get('type'),
            'reason':'Фактическое корпоративное действие; оптимальность не утверждается.',
            'sources':outcomes},
        'runs':[measured_run(d,t) for d in documents for t in ('original_question','source_probe')]}

def get_doc(root,run,cid):
    p=root/'results'/run/cid/'product-result.json';v=load(p)
    v.update(_relative_path=str(p.relative_to(root)),_file_sha256=sha(p));return v

def main():
    p=argparse.ArgumentParser();p.add_argument('--snapshot',type=Path,required=True)
    p.add_argument('--regression-metadata',type=Path,required=True);p.add_argument('--regression-packets',type=Path,required=True)
    p.add_argument('--before',default='baseline-b1c48f6');p.add_argument('--after',required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--holdout-reviewed',type=Path)
    a=p.parse_args();metadata=load(a.regression_metadata)['cases']
    before_path=a.snapshot/'results'/a.before/'product-attestation-before.json'
    before=load(before_path) if before_path.exists() else {'head':get_doc(a.snapshot,a.before,metadata[0]['id'])['declared_product_base']}
    after=load(a.snapshot/'results'/a.after/'product-attestation-before.json')
    data={'schema':'historical-repair-dataviz/1','meta':{
        'title':'PHARMA RADAR · Историческая проверка','generated_at':datetime.now(timezone.utc).isoformat(),
        'qualification':'Ретроспективное воспроизведение источников. Старые15 — раскрытая регрессия; прогноз идеальной точности не заявляется.',
        'baseline_commit':before['head'],'product_commit':after['head'],
        'protocol_sha256':load(a.snapshot/'results'/a.after/'batch-receipt.json')['protocol_sha256'],
        'execution_mode':'CPU · детерминированный оркестр · 0 модельных вызовов · 0 внешних запросов во время replay'},
        'cohorts':[{'id':'regression15','label':'15 прежних случаев','kind':'regression',
            'input_arm':'unchanged_pubmed_packets','runs':[
                {'id':a.before,'label':'До исправления','role':'before','commit':before['head'],'mode':'FULL без LLM'},
                {'id':a.after,'label':'После исправления','role':'after','commit':after['head'],'mode':'FULL без LLM'}]}],
        'cases':[],'baselines':[],'tests':[],
        'limitations':[
            'Прежние 15 случаев были раскрыты ранее и использованы для исправления ошибок; они не являются независимой оценкой прогноза.',
            'Современный PubMed XML и MeSH не удостоверяют историческую веб-версию; строгая защита от всей утечки будущего не установлена.',
            'Исполнялись реальные модули интерпретации, допуска источников, нормализации, расчётов и детерминированного оркестра. Автономный онлайн-поиск и локальная Qwen в этом replay не испытывались.',
            'Клиническое наблюдение, стратегическая рекомендация и корпоративное решение — разные цели. Триаж не преобразуется в прогноз.',
            'Узкая модель намерения компании не обучена и не калибрована. При недостающих данных возвращается null; точность без прогнозов не определена.',
            'Публичные данные не воспроизводят внутренние сведения компаний, бюджеты, переговоры и полные материалы DSMB.',
            'Простые baseline по плану и первичной конечной точке используют заранее подготовленные факты. Это отдельные ориентиры, а не сравнение с обычным ChatGPT.',
            'Синтетические инженерные тесты не входят в исторические результаты. Сравнение с обычным ChatGPT не запускалось.',
            'Публикация на рабочем сайте и общая приёмка не проводились.']}
    baseline_meta={'always_advance':('Всегда продолжать','Постоянное advance без научных данных.'),
        'announced_plan':('Объявленный план','Замороженное до исполнения кодирование сопоставимого плана компании; отсутствующие планы дают null.'),
        'endpoint_strict':('Первичная конечная точка','Существующее historical_screen.predict на заранее кодированных endpoint_flags; не автоматическое чтение статей.')}
    for key,(label,description) in baseline_meta.items():
        data['baselines'].append({'id':key,'cohort_id':'regression15','label':label,'description':description,'predictions':[]})
    for m in metadata:
        packet=load(a.regression_packets/(m['id']+'.json'))
        docs=[get_doc(a.snapshot,r,m['id']) for r in (a.before,a.after)]
        data['cases'].append(case_row(m,packet,docs,'regression15'))
        if docs[0]['input_sha256']!=docs[1]['input_sha256']:raise ValueError('Changed paired input: '+m['id'])
        if docs[0]['baselines']!=docs[1]['baselines']:raise ValueError('Changed baseline: '+m['id'])
        for baseline in data['baselines']:
            v=docs[1]['baselines'][baseline['id']]
            baseline['predictions'].append({'case_id':m['id'],'action':v['prediction'],
                'eligible':v.get('comparison_eligible',True),'reason':v.get('reason')})
    if a.holdout_reviewed:
        h=load(a.holdout_reviewed)
        if h.get('outputs_frozen_before_labels') is not True:raise ValueError('Holdout output freeze receipt required')
        for key in ('cohorts','cases','baselines'):data[key].extend(h.get(key,[]))
        data['holdout_review']=h.get('holdout_review',{})
        data['limitations'].extend(h.get('limitations',[]))
        data['tests'].extend(h.get('tests',[]))
    for receipt in sorted((a.snapshot/'qa').glob('*/receipt.json')):
        v=load(receipt)
        if 'tests_run' in v:data['tests'].append({'name':receipt.parent.name,'passed':v['tests_run']-v.get('failures',0)-v.get('errors',0)-v.get('skipped',0),
            'failed':v.get('failures',0)+v.get('errors',0),'skipped':v.get('skipped',0),
            'receipt':str(receipt.relative_to(a.snapshot)),'sha256':sha(receipt)})
    save(a.output,data)
    csvpath=a.output.with_suffix('.csv')
    with csvpath.open('w',newline='') as f:
        fields=['case_id','cohort_id','asset','cutoff','run_id','track','status','scope_admitted','dossiers','successful_calculations','calculation_holds','prediction','actual','wall_seconds']
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for case in data['cases']:
            for run in case['runs']:
                writer.writerow({k:({'case_id':case['id'],'cohort_id':case['cohort_id'],'asset':case['asset'],'cutoff':case['cutoff'],
                    'actual':(case.get('outcome') or {}).get('action')}|run).get(k) for k in fields})
    print(json.dumps({'data':str(a.output),'sha256':sha(a.output),'cases':len(data['cases'])}))

if __name__=='__main__':main()
