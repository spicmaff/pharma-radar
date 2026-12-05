"""UI adapter to the original commercial intelligence model, no real-data defaults.

All numerical scenario inputs are explicit user assumptions. Simplifying premises
are displayed and recorded. Unknown Russian rights and market remain gates.
"""
import math
from datetime import date
import commercial_intelligence as ci
import decision_policy_v2 as policy

FIELDS={
 "eligible_new_per_year":("Новые клинически подходящие пациенты / год",0,1e8),
 "unmet_need_fraction":("Доля неудовлетворенной потребности (справочно), 0–1",0,1),
 "access_fraction":("Доля доступности, 0–1",0,1),
 "funding_fraction":("Доля финансирования, 0–1",0,1),
 "share_initial":("Начальная доля рынка, 0–1",0,1),
 "share_peak":("Предельная доля рынка, 0–1",0,1),
 "ramp_months":("Период роста доли, месяцев",1,120),
 "net_price_rub":("Чистая цена за единицу, ₽",0,1e10),
 "payer_price_rub":("Цена плательщика за единицу, ₽",0,1e10),
 "variable_cost_rub":("Переменные затраты за единицу, ₽",0,1e10),
 "units_per_patient_month":("Единиц на пациента / месяц (для клеточной терапии — на эпизод)",0,1e5),
 "treatment_months":("Продолжительность курса, месяцев",1,120),
 "fixed_cost_monthly_rub":("Постоянные затраты / месяц, ₽",0,1e12),
 "development_cost_monthly_rub":("Затраты разработки / месяц до запуска, ₽",0,1e12),
 "upfront_rub":("Первоначальные платежи/инвестиции, ₽",0,1e13),
 "royalty_fraction":("Роялти, 0–1",0,1),
 "annual_discount_rate":("Ставка дисконтирования за год, доля",0,3),
 "start_capacity_monthly":("Новых пациентов / месяц, максимум",0,1e7),
 "unit_capacity_monthly":("Единиц / месяц, максимум",0,1e9),
 "launch_month":("Месяц запуска (1 = начало)",1,120),
 "horizon_months":("Горизонт, месяцев",1,120),
 "price_low":("Нижняя чистая цена, ₽",0,1e10),
 "price_high":("Верхняя чистая цена, ₽",0,1e10),
 "share_low":("Нижняя доля рынка, 0–1",0,1),
 "share_high":("Верхняя доля рынка, 0–1",0,1),
}
PREMISES=["Условный расчет, не рыночный прогноз или основание для инвестиции.",
 "Одна непересекающаяся когорта; равномерный приток; начальный запас пациентов равен нулю. Доля неудовлетворенной потребности — справочный показатель; доступ рассчитывается от подходящей когорты без повторного умножения.",
 "Цены и затраты постоянны в рублях; до налогов; без отсрочки платежей.",
 "Предполагаемая дата допуска, патентного доступа, готовности выпуска и финансирования совпадает с заданным месяцем запуска. Реальные права и условия не подтверждены.",
 "Продолжительность лечения задана оператором; это не PFS/OS. Дозирование и цена не извлечены из неподходящих когорт.",
 "Предполагается потребление = продажа. Риск клинического/регуляторного успеха не подменяется вероятностью."]
def schema():
 return {"fields":{k:{"label":x[0],"min":x[1],"max":x[2]} for k,x in FIELDS.items()},"premises":PREMISES,
   "routes":[{"key":k,"label":next((v[1] for v in policy.PROFILES if v[0]==k),k)} for k in ci.ROUTES]}
def number(vals,k):
 v=vals.get(k)
 if v is None or v=="":return None
 if type(v) not in (int,float) or not math.isfinite(v) or not FIELDS[k][1]<=v<=FIELDS[k][2]:raise ValueError("Недопустимый ввод: "+k)
 if k in ("launch_month","horizon_months","treatment_months","ramp_months"):
  if v!=int(v):raise ValueError("Целое число: "+k)
  return int(v)
 return v
def make_case(subject,values,route,start_month):
 if set(values)-set(FIELDS):raise ValueError("Неизвестный вход")
 v={k:number(values,k) for k in FIELDS}
 if not v["horizon_months"] or not v["launch_month"]:raise ValueError("Укажите горизонт и месяц запуска")
 if v["share_peak"] is not None and v["share_initial"] is not None and v["share_peak"]<v["share_initial"]:raise ValueError("Предельная доля меньше начальной")
 if route not in ci.ROUTES:raise ValueError("Неизвестный маршрут")
 date.fromisoformat(start_month+"-01")
 if not subject.get("condition"):raise ValueError("Укажите конкретную когорту и показание в исследовании/сценарии")
 premise="Допущение оператора; "+subject["condition"]
 fixed={"annual_patient_growth":0,"eligible_backlog":0,"backlog_monthly_hazard":0,"annual_net_price_growth":0,"annual_variable_cost_growth":0,"corporate_tax_rate":0,"receivable_delay_months":0,
  "patent_entry_month":v["launch_month"],"regulatory_ready_month":v["launch_month"],"production_ready_month":v["launch_month"],"fixed_cost_start_month":1}
 def node(k,u,src,why=premise):
  x=src.get(k)
  return ci.unknown(u,"Оператор не задал значение; не подставляется") if x is None else ci.assumption(x,u,why)
 inputs={k:node(k,u,fixed if k in fixed else v,"Явное упрощающее условие сценария" if k in fixed else premise) for k,u in ci.INPUT_UNITS.items()}
 modality=subject.get("kind") or "unknown"
 # Cell products require explicitly stated episode units; do not model cells as packs.
 mode="one_time_episode" if modality=="cell" else "monthly_units"
 if mode=="one_time_episode":
  inputs["units_per_episode"]=node("units_per_patient_month",ci.INPUT_UNITS["units_per_episode"],v)
 channels=dict(v,population_fraction=1,reimbursement_ready_month=v["launch_month"])
 h=v["horizon_months"];duration=v["treatment_months"]
 case={"schema":ci.SCHEMA,"scope":{"candidate_id":subject["id"],"name":subject["name"],"indication":subject["condition"],
     "cohort_id":"operator-defined","territory":"RU","as_of":subject["as_of"]},"modality":modality,
   "population_definition":{"status":"assumption","text":premise},
   "sku":{"id":"operator-defined","unit_type":"episode" if mode=="one_time_episode" else "pack_equivalent"},
   "model":{"start_month":start_month,"horizon_months":h,"route":route,"decision_metric":"npv","population_basis":"incident_eligible_patients",
     "treatment_mode":mode,"persistence_basis":"treatment_continuation","currency":"RUB","price_basis":"constant","tax_basis":"pre_tax",
     "funding_mode":"access_fraction_scenario","include_backlog":False,"sales_basis":"consumption_equals_sales_scenario","seasonality":[1/12]*12},
   "inputs":inputs,"channels":[{"id":"one","label":"Условная целевая когорта","partition_definition":"Одна непересекающаяся когорта",
       "inputs":{k:node(k,u,channels) for k,u in ci.CHANNEL_UNITS.items()}}],
   "persistence":ci.assumption([1]*duration,"fraction",premise) if duration else ci.unknown("fraction"),
   "opening_cohorts":[],"investment":[],"competition_events":[],"gates":{k:ci.unknown("boolean","Требуется документальное подтверждение") for k in ci.GATE_LABELS},
   "sources":[],"alternatives":[],"competitors":[]}
 return case,v
def thresholds(case,base):
 # A local derivative is valid here only with access-fraction demand and
 # pre-tax constant pricing (net price does not drive capacity).
 if base["finance"].get("npv_rub") is None:return {"status":"insufficient_inputs"}
 if case["model"]["funding_mode"]!="access_fraction_scenario" or case["model"]["tax_basis"]!="pre_tax":return {"status":"unsupported_model"}
 price=case["inputs"]["net_price_rub"].get("value")
 if type(price) not in (int,float):return {"status":"insufficient_inputs"}
 def value(p):
  return ci.evaluate_case(ci.set_parameter(case,"inputs.net_price_rub",p,"Условная чувствительность цены"))["finance"]["npv_rub"]
 zero,one=value(0),value(1)
 if zero is None or one is None:return {"status":"insufficient_inputs"}
 slope=one-zero
 if slope<=1e-8:return {"status":"no_positive_price_sensitivity","npv_at_zero":zero}
 target=max(0.,-zero/slope)
 if target>1e10:return {"status":"outside_supported_range","minimum_price_rub":None}
 got=value(target)
 if got is None or (zero<0 and abs(got)>max(1.,abs(zero)*1e-6)):return {"status":"recalculation_failed"}
 points=sorted(set([0.,price*.5,price,price*1.5,target]))
 points=[x for x in points if 0<=x<=1e10]
 return {"status":"conditional_break_even","minimum_price_rub":target,"npv_at_threshold":got,"npv_per_rub_price":slope,
     "price_curve":[{"net_price_rub":x,"npv_rub":value(x)} for x in points],
     "limit":"Цена безубыточности NPV при всех прочих заданных допущениях. Не рекомендованная рыночная цена; права, спрос и доступ не подтверждены."}

def calculate(subject,values,route,start_month):
 case,v=make_case(subject,values,route,start_month)
 base=ci.evaluate_case(case)
 results=[{"name":"Базовый","result":base}]
 for name,price,share in [("Нижний","price_low","share_low"),("Верхний","price_high","share_high")]:
  if v[price] is None or v[share] is None:continue
  if v["net_price_rub"] is not None and (name=="Нижний" and v[price]>v["net_price_rub"] or name=="Верхний" and v[price]<v["net_price_rub"]):raise ValueError("Границы цены не окружают базу")
  if v["share_peak"] is not None and (name=="Нижний" and v[share]>v["share_peak"] or name=="Верхний" and v[share]<v["share_peak"]):raise ValueError("Границы доли не окружают базу")
  val=dict(values,net_price_rub=v[price],share_peak=v[share],share_initial=min(v["share_initial"],v[share]) if v["share_initial"] is not None else None)
  c,_=make_case(subject,val,route,start_month)
  results.append({"name":name,"result":ci.evaluate_case(c)})
 return {"status":"operator_assumption_only","premises":PREMISES,"case":case,"scenarios":results,"thresholds":thresholds(case,base),
       "recommendation":"Сопоставить диапазон NPV и документально закрыть условия маршрута; не трактовать сценарий как рыночный прогноз."}
