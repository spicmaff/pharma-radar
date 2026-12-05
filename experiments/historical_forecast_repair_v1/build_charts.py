"""Export publication-ready charts from measured dataviz JSON, never fabricated data."""
import argparse
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

COLORS={'bg':'#101414','panel':'#171e1e','text':'#f2f1e9','muted':'#b8c2bd','lime':'#dffc84','blue':'#9bbffc','pink':'#d5b3f5','held':'#687775','bad':'#f39c91'}
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':11,'figure.facecolor':COLORS['bg'],
    'axes.facecolor':COLORS['bg'],'axes.edgecolor':COLORS['muted'],'axes.labelcolor':COLORS['text'],
    'text.color':COLORS['text'],'xtick.color':COLORS['text'],'ytick.color':COLORS['text'],
    'grid.color':'#35413f','savefig.facecolor':COLORS['bg'],'svg.fonttype':'none'})

def selected(case,run):return next((v for v in case['runs'] if v['run_id']==run and v['track']=='original'),None)
def decorate(ax):
    ax.spines[['top','right']].set_visible(False);ax.set_axisbelow(True);ax.grid(axis='x',alpha=.5)
def save(fig,out,name,files):
    for ext in ('png','svg'):
        p=out/(name+'.'+ext);fig.savefig(p,dpi=190,bbox_inches='tight');files.append({'file':p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    plt.close(fig)

def main():
    p=argparse.ArgumentParser();p.add_argument('--input',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    d=json.loads(a.input.read_text());a.output.mkdir(parents=True,exist_ok=True);files=[]
    cohort=next(x for x in d['cohorts'] if x['kind']=='regression');cases=[x for x in d['cases'] if x['cohort_id']==cohort['id']]
    runs=cohort['runs'];before=next(x for x in runs if x['role']=='before');after=next(x for x in runs if x['role']=='after')
    stages=[('scope_admitted','Интерпретирован запрос'),('dossiers','Создано досье'),('claim_count','Есть численное наблюдение'),('successful_calculations','Есть успешный расчёт'),('prediction','Есть корпоративный прогноз')]
    fig,ax=plt.subplots(figsize=(12,5.8));ys=np.arange(len(stages))
    for offset,run,color in [(-.18,before,COLORS['blue']),(.18,after,COLORS['lime'])]:
        values=[]
        for key,label in stages:
            values.append(sum(bool((selected(c,run['id']) or {}).get(key)) for c in cases))
        ax.barh(ys+offset,values,height=.32,label=run['label'],color=color)
        for y,v in zip(ys+offset,values):ax.text(v+.15,y,f'{v}/{len(cases)}',va='center',color=color)
    ax.set_yticks(ys,[v for _,v in stages]);ax.invert_yaxis();ax.set_xlim(0,len(cases)+2)
    ax.set_xlabel('Число независимых случаев · исходная формулировка');decorate(ax);ax.legend(frameon=False)
    fig.suptitle('PHARMA RADAR / Один и тот же исторический вход',x=.12,ha='left',fontsize=20,fontweight='bold')
    fig.text(.12,-.04,'15 раскрытых задач: инженерная регрессия. Досье, численный расчёт и прогноз решения — разные результаты.',color=COLORS['muted'],fontsize=10)
    save(fig,a.output,'01_same_inputs_pipeline',files)

    for cohort in d['cohorts']:
        rows=[x for x in d['cases'] if x['cohort_id']==cohort['id']]
        run=next((x for x in cohort['runs'] if x['role']=='after'),cohort['runs'][-1])
        series=[('PHARMA RADAR',{x['id']:(selected(x,run['id']) or {}).get('prediction') for x in rows})]
        for b in d['baselines']:
            if b['cohort_id']==cohort['id']:series.append((b['label'],{v['case_id']:v['action'] if v.get('eligible',True) else None for v in b['predictions']}))
        fig,ax=plt.subplots(figsize=(12,4.8));ys=np.arange(len(series));stats=[]
        for i,(label,preds) in enumerate(series):
            correct=wrong=unknown=abstain=0
            for c in rows:
                pred=preds.get(c['id']);gold=c.get('outcome') or {}
                if pred is None:abstain+=1
                elif gold.get('qualified') is False or gold.get('action') not in ('advance','stop'):unknown+=1
                elif pred==gold['action']:correct+=1
                else:wrong+=1
            left=0
            for count,color,name in [(correct,COLORS['lime'],'Совпало'),(wrong,COLORS['bad'],'Не совпало'),(unknown,COLORS['pink'],'Нет квалифицированной метки'),(abstain,COLORS['held'],'Отказ от прогноза')]:
                ax.barh(i,count,left=left,color=color,label=name if i==0 else None,height=.52);left+=count
            accuracy=f'{correct}/{correct+wrong}' if correct+wrong else 'не определено'
            ax.text(len(rows)+.15,i,f'Покрытие {correct+wrong+unknown}/{len(rows)} · совпадение {accuracy}',va='center',fontsize=10)
        ax.set_yticks(ys,[x[0] for x in series]);ax.invert_yaxis();ax.set_xlim(0,len(rows)+6)
        ax.set_xlabel('Случаи · отказы сохраняются в знаменателе покрытия');decorate(ax)
        ax.legend(frameon=False,loc='upper center',bbox_to_anchor=(.5,-.18),ncol=2,fontsize=9)
        fig.suptitle('PHARMA RADAR / '+cohort['label'],x=.12,ha='left',fontsize=20,fontweight='bold')
        fig.text(.12,-.12,'Совпадение с действием компании не доказывает клинический успех или оптимальность её стратегии.',color=COLORS['muted'],fontsize=10)
        save(fig,a.output,'02_decisions_'+cohort['id'],files)

    fig,ax=plt.subplots(figsize=(12,6.8))
    ordered=sorted(cases,key=lambda c:(selected(c,after['id']) or {}).get('wall_seconds',0))
    for i,c in enumerate(ordered):
        b=(selected(c,before['id']) or {}).get('wall_seconds');v=(selected(c,after['id']) or {}).get('wall_seconds')
        if b is None or v is None:continue
        ax.plot([b,v],[i,i],color=COLORS['held']);ax.scatter(b,i,color=COLORS['blue'],s=38,label='До исправления' if i==0 else None)
        ax.scatter(v,i,color=COLORS['lime'],s=38,label='После исправления' if i==0 else None)
    ax.set_yticks(range(len(ordered)),[c['asset'] for c in ordered]);ax.set_xlabel('Фактическое время исходного маршрута, с');decorate(ax);ax.legend(frameon=False)
    fig.suptitle('PHARMA RADAR / Цена выполненной работы',x=.12,ha='left',fontsize=20,fontweight='bold')
    fig.text(.12,-.04,'CPU replay, локальная модель выключена. Сравнивается разный объём выполненной работы; это не SLA рабочего сайта.',color=COLORS['muted'],fontsize=10)
    save(fig,a.output,'03_measured_runtime',files)
    receipt={'schema':'historical-repair-plots/1','input_sha256':hashlib.sha256(a.input.read_bytes()).hexdigest(),
        'matplotlib':matplotlib.__version__,'numpy':np.__version__,'artifacts':files,'data_generated':False}
    (a.output/'chart-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps({'artifacts':len(files)}))

if __name__=='__main__':main()
