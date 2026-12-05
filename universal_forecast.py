"""Conservative registry-event activity forecasts using existing tested methods.

Only broad, current-vintage disease selections can feed the diagnostic.
Never forecast efficacy, registration probability, population, or revenue
from publication/registry volume. All selected events precede dossier cap.
"""
from datetime import date,timedelta
from collections import Counter
import calendar,json,statistics,math
from pathlib import Path
from commercial_methods import gamma_poisson_forecast,rolling_origin_backtest
from universal_scope import digest

def unavailable(reason):return {"status":"unavailable","reason":reason,"target":"monthly_CTgov_first_posted_protocol_count"}
def activity(plan,selection_path):
    if "US" not in plan["registries"] or "first_posted" not in plan["events"]:return unavailable("No CT.gov first-posted selection")
    if not plan.get("condition") or any(plan.get(k) for k in ("products","mechanisms","classes","targets","specific_modalities","identifiers","phases","sites")):
        return unavailable("Only unqualified disease scope; product/advanced predicates are not interchangeable with study counts")
    if not Path(selection_path).is_file():return unavailable("Selection receipt absent")
    s=json.loads(Path(selection_path).read_text());i=s["index"]
    if s["plan_sha256"]!=plan["plan_sha256"]:raise ValueError("Forecast selection mismatch")
    if i["invalid"] or s["later_version_excluded"] or plan["as_of"]<i["archive_captured_at"][:10]:
        return unavailable("Incomplete current-vintage observation history or historical cutoff")
    data_date=(i.get("independent_live",{}).get("version",{}).get("dataTimestamp") or "")[:10]
    # The independent current timestamp is only an additional conservative upper bound.
    end=min(plan["end"],i["archive_captured_at"][:10],data_date or i["archive_captured_at"][:10])
    start=date.fromisoformat(plan["start"]);end=date.fromisoformat(end)
    months=[];y,m=start.year,start.month
    while (y,m)<=(end.year,end.month):
        first=date(y,m,1);last=date(y,m,calendar.monthrange(y,m)[1])
        if first>=start and last<=end:months.append((y,m))
        y,m=(y+1,1) if m==12 else (y,m+1)
    if len(months)<18:return unavailable("Require at least 18 complete months (12 training + 6 rolling tests)")
    counts=Counter(e["date"][:7] for e in s["events"] if e["type"]=="first_posted")
    hist=[{"period":y*12+m-1,"month":f"{y:04d}-{m:02d}","value":counts[f"{y:04d}-{m:02d}"],"exposure":calendar.monthrange(y,m)[1]} for y,m in months]
    if not sum(x["value"] for x in hist):return unavailable("No observed study events")
    bt=rolling_origin_backtest(hist,min_train=12,unit="protocols / calendar month",interval_mass=.9)
    rates=[x["value"]/x["exposure"] for x in hist]
    mean=statistics.fmean(rates);disp=sum((x["value"]-mean*x["exposure"])**2/(mean*x["exposure"]) for x in hist)/(len(hist)-1)
    recent=statistics.fmean(rates[-6:]);past=statistics.fmean(rates[:-6])
    ratio=recent/past if past else None
    metric=bt["metrics"]["gamma_poisson"];naive=bt["metrics"]["naive"]
    reasons=[]
    if metric["interval_coverage"] is None or metric["interval_coverage"]<.75:reasons.append("Retrospective coverage below 75% diagnostic gate")
    if metric["wape"] is None or naive["wape"] is None or metric["wape"]>naive["wape"]*1.1:reasons.append("Constant-rate error materially worse than naive baseline")
    if disp>2:reasons.append("Overdispersion relative to constant-rate assumption")
    if ratio is None or not .67<=ratio<=1.5:reasons.append("Material recent rate shift")
    y,m=months[-1];future=[]
    for _ in range(3):
        y,m=(y+1,1) if m==12 else (y,m+1)
        if date(y,m,1)<=end:continue
        pred=gamma_poisson_forecast([x["value"] for x in hist],[x["exposure"] for x in hist],future_exposure=calendar.monthrange(y,m)[1])
        if pred["interval"] is None:reasons.append("Predictive interval unavailable")
        future.append({"month":f"{y:04d}-{m:02d}","mean":pred["mean"],"interval":pred["interval"]})
    # December partial data must not be used, but the forecast starts after the
    # last complete month. Any partially observed month is skipped above.
    return {"status":"diagnostic_gate_failed" if reasons else "conditional_research_forecast",
        "target":"monthly_CTgov_first_posted_protocol_count","history":hist,"forecast":[] if reasons else future,
        "diagnostics":bt["metrics"],"rolling_folds":len(bt["folds"]),"backtest":bt,
        "overdispersion":disp,"recent_rate_ratio":ratio,"gate_reasons":reasons,
        "source_sha256":i["archive_sha256"],"selection_sha256":digest(s),"history_sha256":digest(hist),
        "limit":"Single-vintage retrospective diagnostic; historical labels and original availability not validated. Conditional count model, never a clinical or commercial prediction. Forecast interval is not a calibrated business confidence interval."}
