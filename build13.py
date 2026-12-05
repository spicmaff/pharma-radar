from pathlib import Path as P
import json,hashlib,zipfile
S=P('static')
dates=json.load(open('dates13.json'));win=[]
for i in [1,2]:
 v=json.load(open(S/f'window{i}.json'));f=json.load(open(S/f'fda{i}.json'))
 rows=v['rows'];assert v['sha256']==hashlib.sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
 assert all(x['status']=='ok' for x in v['coverage']) and f['available'] and f['last_modified']=='2026-12-02'
 by={r['nct']:r for r in rows};assert all(by[r['nct']]['event']==r['event'] for r in rows)
 assert len(by)==[1190,1346][i-1] and all(v['start']<=r['date']<=v['end'] for r in rows)
 win.append(dict(start=v['start'],end=v['end'],time=v['loaded_to'],cov=v['coverage'],rows=len(rows),n=len(by),results=sum(x['event']=='trial_results' for x in by.values()),first=sum(x['event']=='trial_first' for x in by.values()),updates=sum(x['event']=='trial_update' for x in by.values()),unknown=sum(r['kind']=='unknown' for r in rows),fda=f['items']))
 print(win[-1]['n'],win[-1]['results'],win[-1]['first'],win[-1]['updates'])
for n,t in dates.items():
 r=by[n];assert r['status']==t['overallStatus']
 t.update(phase=r['phase'],cc=' · '.join(r['countries']))
assert 'futility' in dates['NCT05964413']['whyStopped']
(S/'issue13.js').write_text(P('issue13.js').read_text().replace('__DATA__',json.dumps(dict(windows=win,dates=dates),ensure_ascii=False).replace('<',r'\u003c')))
(S/'issue13.html').write_bytes(P('issue13.html').read_bytes())
names=['window1.json','window2.json','fda1.json','fda2.json','issue13.html','issue13.js']
with zipfile.ZipFile(S/'case13.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
 for f in names:z.write(S/f,f)
 for f in ['capture13.py','build13.py','dates13.json','query_live.py','decision_geo.py','query_fda.py','issue13.js','issue13.html']:z.write(f,'src/'+f)
 z.writestr('README.txt','Откройте issue13.html в браузере после распаковки. PDF формируется кнопкой печати. Окна выгружены 4 декабря 2026 по текущим полям. Файлы window1/2 — нормализованные строки CT.gov. fda1/2 — первичные одобрения из текущей выгрузки Drugs@FDA с датой обновления 02.12.2026. В src — код подборки и интерфейса. Для сборки из зафиксированных входов скопируйте window1/2 и fda1/2 в src/static, запустите python build13.py из src. Для обновления только CT.gov в отдельной копии используйте python capture13.py с установленным httpx. Повторная выгрузка изменит состав. Сборка намеренно проверяет числа, сроки и статусы именно этого выпуска. Текст пяти решений выбран и проверен вручную. Полная система остаётся на сервере.')
