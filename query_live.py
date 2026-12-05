"""Read-only, bounded ClinicalTrials.gov search. No raw operator text leaves this process."""
import datetime as dt
import copy
import functools, time, re, json, concurrent.futures as cf
import httpx
URL='https://clinicaltrials.gov/api/v2/studies'
# Controlled CT.gov site geography shared by normal, exact-ID and archive paths.
# EU means the 27 member states, not every country in continental Europe.
C={'US':'United States','JP':'Japan','CN':'China','RU':'Russia','GB':'United Kingdom',
   'DE':'Germany','FR':'France','CA':'Canada','AU':'Australia','IN':'India',
   'KR':'South Korea','CH':'Switzerland','IL':'Israel','BR':'Brazil','IT':'Italy','ES':'Spain',
   'AT':'Austria','BE':'Belgium','BG':'Bulgaria','HR':'Croatia','CY':'Cyprus','CZ':'Czechia',
   'DK':'Denmark','EE':'Estonia','FI':'Finland','GR':'Greece','HU':'Hungary','IE':'Ireland',
   'LV':'Latvia','LT':'Lithuania','LU':'Luxembourg','MT':'Malta','NL':'Netherlands','PL':'Poland',
   'PT':'Portugal','RO':'Romania','SK':'Slovakia','SI':'Slovenia','SE':'Sweden','NO':'Norway'}
EU_CODES=('AT','BE','BG','HR','CY','CZ','DK','EE','FI','FR','DE','GR','HU','IE','IT',
          'LV','LT','LU','MT','NL','PL','PT','RO','SK','SI','ES','SE')
COUNTRY_ALIASES={'United States of America':'United States','Russian Federation':'Russia',
                 'Czech Republic':'Czechia','Korea, Republic of':'South Korea',
                 'Republic of Korea':'South Korea','UK':'United Kingdom'}

def country_names(code):
 if code=='EU':return tuple(C[k] for k in EU_CODES)
 if code not in C:raise ValueError('Неизвестный код страны исследования: '+str(code))
 return (C[code],)

def country_codes(codes):
 if not isinstance(codes,(list,tuple)):raise ValueError('Страны исследования должны быть списком кодов.')
 out=list(dict.fromkeys(codes))
 for code in out:country_names(code)
 return out

def site_countries(values):
 return sorted({COUNTRY_ALIASES.get(C.get(v,v),C.get(v,v)) for v in values if isinstance(v,str) and v})

def project_countries(sites,codes=None):
 names=set(site_countries(sites))
 selected=list(C)+['EU'] if codes is None else country_codes(codes)
 return [code for code in selected if names.intersection(country_names(code))]

FIELDS='NCTId,Acronym,OfficialTitle,BriefTitle,OverallStatus,Phase,LocationCountry,Condition,InterventionName,InterventionType,InterventionOtherName,InterventionDescription,DesignPrimaryPurpose,StudyFirstPostDate,ResultsFirstPostDate,LastUpdatePostDate'
from query_indications import CONDITIONS, canonical, record_basis
CELL=re.compile(r'\b(?:car[ -]?(?:t|nk|macrophage)s?|(?:t|nk|b|stem|stromal|progenitor|autologous|allogeneic|dendritic|effector|killer|engineered|mesenchymal|cord blood|natural killer)[ -]cells?|cellular therapy|cell therapy|tumou?r[- ]infiltrating lymphocytes?|tcr[- ]t|(?:[a-z]+)cel)\b',re.I)
SKIP=re.compile(r'\b(?:placebo|saline|vehicle|no intervention|standard of care|usual care|best supportive care|sham|normal care|physiological solution)\b',re.I)
INN=re.compile(r'\b[a-z]{3,}(?:mab|nib|tinib|lisib|ciclib|sertib|parib|gliflozin|gliptin|glutide|statin|vir|pril|sartan|prazole|flozin|pib|zomib|grel|zumab|limab|olol|terol|zepam|caine|rubicin|taxel|platin|mycin|cycline|vaptan|lukast|oxetine|afil|zolam|dronate|tidine|abine|tabine|trexed|amide|sone|cort|lactone|formin|arin|asone|zole|estrant|grelor|triptan|clax|navir|penem|cept|grastim|leukin|tropin)\b',re.I)
OTHER=re.compile(r'(?:vaccin|vector|therapy|antibody|immunoglobulin|plasma|implant|infusion of|chemotherapy|radiotherapy|regimen|investigator|control group|transplant|inhibitor|treatment|background|medication|combination|protocol|unknown|matched|study drug|\bdrug [a-z0-9]\b)',re.I)
_CELL_PRODUCT=re.compile(r'\b(?:car[- ](?:nk|t)(?:[ -]cells?)?|(?:natural killer|nk|t|stem|dendritic)[ -]cells?|tumou?r[- ]infiltrating lymphocytes?)\b',re.I)

def intervention_role(x):
 aliases=x.get('otherNames') or []
 description=str(x.get('description') or '').strip()
 explicit=r'(?:lymphodepletion|lymphodepleting (?:chemotherapy|conditioning)|conditioning chemotherapy)'
 if any(re.fullmatch(explicit,str(alias).strip(),re.I) for alias in aliases) or re.match(explicit+r'\b',description,re.I):
  return 'conditioning'
 if re.search(r'\((?:diagnostic|imaging|tracer)\)\s*$',str(x.get('name') or ''),re.I):
  return 'imaging'
 return ''

def _cell_metadata(x,title):
 # A coded biologic can be named only by its trial code. Confirm the same
 # intervention's identity; a title or a mention in a conditioning drug is insufficient.
 if x.get('type') not in ('BIOLOGICAL','GENETIC') or intervention_role(x):
  return ''
 if any(_CELL_PRODUCT.search(v) for v in x.get('otherNames',[]) if isinstance(v,str)):
  return 'intervention_other_name'
 if not _CELL_PRODUCT.search(title or ''):
  return ''
 label=re.split(r'[.;\n]',str(x.get('description') or ''),maxsplit=1)[0][:220]
 match=_CELL_PRODUCT.search(label)
 if not match:
  return ''
 before=label[:match.start()]
 if re.search(r'conditioning|lymphodeplet|antibod|bispecific|preced|before|prior to|after|supportive|for use with|activation of|induces? |recruit[s ]|targets? (?:endogenous |the )?$|viral vector|nanoparticle|exosome|cell[ -]free',before,re.I):
  return ''
 return 'intervention_description_and_title'

def _kind(x,title=''):
 name=str(x.get('name','')).strip();typ=x.get('type')
 if not name or SKIP.search(name) or typ not in ('DRUG','BIOLOGICAL','GENETIC'):return None
 if re.match(r'\s*(?:rescue (?:medications?|treatments?)|(?:pre|co)[ -]?medications?|supportive (?:medications?|care)|investigator[’\']s choice|physician[’\']s choice|continue .{0,35} inhibitors? treatment)\b',name,re.I):return 'unknown'
 if (CELL.search(name) or re.search(r'\b(?:car[ -](?:transduced|modified|engineered)[ -](?:pbl|lymphocytes?)|(?:peripheral blood|gene modified|engineered|autologous) lymphocytes?)\b',name,re.I)) and not re.search(r'\b(?:cell[- ]free|cell line|cell lysate|cell death|cell receptor inhibitor)\b',name,re.I):return 'cell'
 if _cell_metadata(x,title):return 'cell'
 if INN.search(name):return 'molecule'
 if typ=='DRUG' and re.fullmatch(r'[A-Za-z]{5,30}',name) and not OTHER.search(name):return 'molecule'
 return 'unknown'
def _params(country,group,first,last,condition):
 field={'first':'StudyFirstPostDate','results':'ResultsFirstPostDate'}.get(group,'LastUpdatePostDate')
 names=country_names(country)
 # Keep the canonical US clause stable for the legacy regional projector.
 if country!='US':names+=tuple(a for a,b in COUNTRY_ALIASES.items() if b in names)
 location=' OR '.join(f'AREA[LocationCountry]"{name}"' for name in names)
 if len(names)>1:location='('+location+')'
 term=f'AREA[{field}]RANGE[{first}, {last}] AND AREA[StudyType]INTERVENTIONAL AND {location} AND (AREA[InterventionType]DRUG OR AREA[InterventionType]BIOLOGICAL OR AREA[InterventionType]GENETIC)'
 if group=='cells':term+=' AND (AREA[InterventionName]"CAR T" OR AREA[InterventionName]"CAR-T" OR AREA[InterventionName]"cells" OR AREA[InterventionName]"cell therapy" OR AREA[BriefTitle]"CAR-NK" OR AREA[BriefTitle]"CAR-T" OR AREA[BriefTitle]"cell therapy" OR AREA[BriefTitle]"tumor-infiltrating lymphocytes")'
 params={'query.term':term,'sort':field+':desc','pageSize':{'results':40,'updates':30,'cells':20,'first':30}[group],'fields':FIELDS,'countTotal':'true'}
 if condition in CONDITIONS.values():params['query.cond']=condition
 return params
@functools.lru_cache(maxsize=72)
def _read(cc,group,start,end,condition,bucket):
 params=_params(cc,group,start,end,condition)
 response=httpx.get(URL,params=params,timeout=httpx.Timeout(5,connect=3),follow_redirects=False,headers={'User-Agent':'PharmaRadar/3 research discovery'})
 response.raise_for_status()
 if len(response.content)>6000000:raise ValueError('response size')
 obj=response.json()
 if not isinstance(obj,dict) or not isinstance(obj.get('studies'),list) or len(obj['studies'])>params['pageSize']:raise ValueError('response shape')
 return obj
def _extract(row,start,end,countries,kinds,local_term=''):
 p=row['protocolSection'];ident=p['identificationModule'];nct=ident['nctId']
 if not re.fullmatch('NCT[0-9]{8}',nct):return
 regions={x.get('country') for x in p.get('contactsLocationsModule',{}).get('locations',[])}
 cc=project_countries(regions,countries if countries else None)
 if not cc:return
 stat=p['statusModule'];title=ident.get('briefTitle') or nct
 names=p.get('armsInterventionsModule',{}).get('interventions',[])
 conditions=p.get('conditionsModule',{}).get('conditions',[])
 basis=record_basis(local_term,conditions,title,[nct]+[x.get('name','') for x in names])
 if not basis:return
 phase=p.get('designModule',{}).get('phases',[]);status=stat.get('overallStatus','UNKNOWN')
 for field,event in [('resultsFirstPostDateStruct','trial_results'),('studyFirstPostDateStruct','trial_first'),('lastUpdatePostDateStruct','trial_update')]:
  date=stat.get(field,{}).get('date','')
  if re.fullmatch(r'\d{4}-\d{2}-\d{2}',date) and start<=date<=end:break
 else:return
 if status in ['TERMINATED','WITHDRAWN','SUSPENDED']:
  priority=3;reason='Проверить причину остановки. Не включать автоматически.'
 elif event=='trial_results' and 'PHASE3' in phase:
  priority=1;reason='Впервые опубликованы результаты III фазы. Проверить конечные точки и безопасность.'
 elif event=='trial_results':
  priority=2;reason='Впервые опубликованы результаты. Эффект ещё не оценён.'
 elif event=='trial_first':
  priority=3;reason='Новая регистрация исследования. Результаты за период не подтверждены.'
 else:
  priority=3;reason='Карточка обновилась. Изменение может быть административным.'
 groups={'cell':[],'molecule':[],'unknown':[]}
 for x in names:
  k=_kind(x,title)
  if k and x['name'] not in groups[k]:groups[k].append(x['name'])
 for kind,drugs in groups.items():
  if not drugs or (kind!='unknown' and kind not in kinds):continue
  if kind=='unknown' and set(kinds)!={'molecule','cell'} and any(groups[k] for k in kinds):continue
  yield dict(name=' / '.join(drugs[:4])[:240],nct=nct,kind=kind,countries=cc,event=event,date=date,title=title[:450],source='ClinicalTrials.gov',url='https://clinicaltrials.gov/study/'+nct,phase=' / '.join(phase) or 'N/A',status=status,observation_id=None,asset_id=None,reason=reason,priority=priority,interventions=drugs,intervention_roles={i['name']:role for i in names if i.get('name') and (role:=intervention_role(i))},modality_basis={i['name']:_cell_metadata(i,title) or 'intervention_name_type' for i in names if i.get('name') in drugs},source_conditions=conditions,source_has_results=row.get('hasResults',bool(row.get('resultsSection')) if 'resultsSection' in row else None),source_result_posted=stat.get('resultsFirstPostDateStruct',{}).get('date'),source_keywords=p.get('conditionsModule',{}).get('keywords',[]),source_title=title,source_acronym=ident.get('acronym'),source_official_title=ident.get('officialTitle'),source_design=p.get('designModule',{}),source_eligibility=p.get('eligibilityModule',{}),source_interventions=drugs,source_intervention_records=copy.deepcopy(names),indication_basis=basis,primary_purpose=p.get('designModule',{}).get('designInfo',{}).get('primaryPurpose',''))
def _shortlist(rows,countries,kinds,limit):
 # Ensure representation of product types and countries before filling remaining slots.
 by=sorted(rows,key=lambda x:(x['priority'],-int(x['date'].replace('-','')),x['nct']))
 out=[]
 for kind in kinds:
  for cc in countries:
   hit=next((r for r in by if r['kind']==kind and cc in r['countries'] and r['status'] not in ['TERMINATED','WITHDRAWN','SUSPENDED']),None)
   if hit and hit not in out:out.append(hit)
 out.extend(x for x in by if x not in out)
 return sorted(out[:limit],key=lambda x:(x['priority'],-int(x['date'].replace('-','')),x['nct']))
def live(start,end,countries,kinds,text=''):
 first=dt.date.fromisoformat(start);last=dt.date.fromisoformat(end)
 if first>last:raise ValueError('Обратный интервал')
 start,end=first.isoformat(),last.isoformat()
 cc=country_codes(countries)
 kk=list(dict.fromkeys(k for k in kinds if k in ('molecule','cell')))
 raw=(text or '').strip().casefold().replace('ё','е');condition=canonical(raw)
 notes=['ClinicalTrials.gov · страны означают площадки исследования. Решения регуляторов ищутся отдельно.','Срез ограничен по каждой стране 40 записями результатов, 30 обновлениями и до 20 дополнительными записями клеточной терапии. Один NCT может относиться к нескольким странам.','Показаны вмешательства, включая возможные препараты сравнения. Тип предварительный, по названию и категории. Приоритет означает порядок проверки, не доказанную эффективность.']
 if raw and not condition:notes.append('Текстовый фильтр применён локально к полученной выборке. В реестр не отправлялся.')
 if not cc or not kk:return dict(items=[],unknown=[],coverage=[],notes=['Нет поддерживаемых регионов или типов.'])
 groups=['results','updates']+(['cells'] if 'cell' in kk else [])
 with cf.ThreadPoolExecutor(max_workers=5) as pool:
  requests={(k,g):pool.submit(_read,k,g,start,end,condition,int(time.time()//900)) for k in cc for g in groups}
 rows={};coverage=[]
 for k in cc:
  seen=set();info=dict(country=k,total=None,loaded=0,results_total=None,results_loaded=0,status='ok',failed=[])
  for g in groups:
   try:
    data=requests[k,g].result()
    if g=='updates':info['total']=data.get('totalCount')
    if g=='results':info.update(results_total=data.get('totalCount'),results_loaded=len(data['studies']))
    for obj in data['studies']:
     try:
      nct=obj['protocolSection']['identificationModule']['nctId']
      if re.fullmatch('NCT[0-9]{8}',nct):seen.add(nct)
      for r in _extract(obj,start,end,cc,kk,condition or raw):rows[(r['nct'],r['kind'])]=r
     except (KeyError,ValueError,TypeError,AttributeError):info['status']='partial'
   except Exception:
    info['status']='partial';info['failed'].append(g)
  info['loaded']=len(seen)
  if len(info['failed'])==len(groups):info['status']='unavailable'
  if info['status']!='ok':notes.append(C.get(k,'ЕС-27')+' · часть запросов недоступна. Отсутствие записи нельзя трактовать как отсутствие событий.')
  coverage.append(info)
 known=[v for v in rows.values() if v['kind']!='unknown'];unknown=[v for v in rows.values() if v['kind']=='unknown']
 return dict(items=_shortlist(known,cc,kk,30),unknown=_shortlist(unknown,cc,['unknown'],8),coverage=coverage,notes=notes,matched=len(known),unknown_count=len(unknown),start=start,end=end)
