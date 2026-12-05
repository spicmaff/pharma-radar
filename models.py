from itertools import combinations
from pydantic import BaseModel,ConfigDict,Field,model_validator
class Inputs(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    eligible:float=Field(default=1000,ge=0,le=1e8)
    tested:float=Field(default=.6,ge=0,le=1)
    uptake:float=Field(default=.2,ge=0,le=1)
    duration:int=Field(default=6,ge=1,le=60)
    packs:float=Field(default=1,gt=0,le=100)
    price:float=Field(default=40000,ge=0,le=1e8)
    launch:int=Field(default=1,ge=1,le=12)
    margin:float=Field(default=.5,ge=0,le=1)
    cost:float=Field(default=0,ge=0,le=1e13)
    success:float=Field(default=1,ge=0,le=1)
    discount:float=Field(default=.12,ge=0,le=1)
def projection(x):
    starts=x.eligible*x.tested*x.uptake/12
    months=[]
    for month in range(1,13):
        cohorts=max(0,min(month-x.launch+1,x.duration))
        packs=cohorts*starts*x.packs
        months.append(dict(month=month,starts=starts if month>=x.launch else 0,packs=packs,revenue=packs*x.price))
    total=sum(v['packs'] for v in months)
    sales=sum(v['revenue'] for v in months)
    tail=starts*(13-x.launch)*x.packs*x.duration-total
    pv=sum(v['revenue']*x.margin*x.success/(1+x.discount)**(v['month']/12) for v in months)-x.cost
    return dict(starts=starts*(13-x.launch),packs=total,carry=round(tail,8),sales=sales,pv=pv,monthly=months)
def simulate(params):
    x=Inputs.model_validate(params)
    stats=projection(x)
    sensitivity=[]
    for field in ('eligible','tested','uptake','duration','packs','price','launch'):
        val=getattr(x,field)
        if field=='launch': lo,hi=max(1,val-1),min(12,val+1)
        elif field=='duration': lo,hi=max(1,val-1),min(60,val+1)
        else:
            ceiling={'eligible':1e8,'tested':1,'uptake':1,'packs':100,'price':1e8}[field]
            lo,hi=val*.8,min(val*1.2,ceiling)
        a=x.model_dump(); b=dict(a); a[field]=lo; b[field]=hi
        sensitivity.append(dict(field=field,low=lo,high=hi,low_sales=projection(Inputs.model_construct(**a))['sales'],high_sales=projection(Inputs.model_construct(**b))['sales']))
    return dict(inputs=x.model_dump(),**stats,sensitivity=sensitivity)
class Project(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    name:str=Field(min_length=1,max_length=100)
    value:float=Field(ge=0,le=1e12)
    resource:float=Field(gt=0,le=1e9)
class Portfolio(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    capacity:float=Field(ge=0,le=1e9)
    projects:list[Project]=Field(min_length=1,max_length=16)
    @model_validator(mode='after')
    def names_unique(self):
        if len({p.name for p in self.projects})!=len(self.projects): raise ValueError('Названия проектов должны различаться')
        return self
def optimize(params):
    x=Portfolio.model_validate(params)
    best=(0,0,())
    for k in range(1,len(x.projects)+1):
        for group in combinations(x.projects,k):
            used=sum(p.resource for p in group)
            if used<=x.capacity:
                candidate=(sum(p.value for p in group),-used,tuple(sorted(p.name for p in group)))
                if candidate>best: best=candidate
    return dict(selected=best[2],value=best[0],used=-best[1],available=x.capacity)

