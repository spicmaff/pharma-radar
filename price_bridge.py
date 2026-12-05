"""Reconcile documented consignment flows and manufacturer net sales for one SKU."""
from datetime import date
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import hashlib
import json
import re


METHOD = 'manufacturer-consignment/1'
FIELDS = {'sku','unit','period_start','period_end','cash_as_of','register_basis','register_ref',
          'price','discount','rebate','other_tax','lots','events','fx_quotes'}
EVENT_FIELDS = {
    'order': {'packs'}, 'delivery': {'packs','order_id'}, 'consigned_loss': {'packs'},
    'sale': {'packs','fx_id'}, 'consumption': {'packs'}, 'buyer_loss': {'packs'},
    'cash': {'currency','amount','sale_id','basis','fx_id'},
}


def fields(obj, allowed):
    if not isinstance(obj, dict) or set(obj) - set(allowed):
        raise ValueError('Неизвестный параметр в записи')
    return obj


def label(value):
    if (not isinstance(value, str) or len(value) > 500 or value.strip().casefold() in
            {'','unknown','unspecified','not provided','none','null','n/a','неизвестно','нет данных','не указано','—','-'}):
        raise ValueError('Требуется идентификатор или ссылка на основание')
    return value.strip()


def day(value):
    try:
        if not isinstance(value,str) or len(value) != 10:
            raise ValueError()
        d = date.fromisoformat(value)
        if d.isoformat() != value:
            raise ValueError()
        return d
    except ValueError as exc:
        raise ValueError('Дата в формате YYYY-MM-DD') from exc


def number(value):
    if type(value) not in (int,float,str) or len(str(value)) > 64:
        raise ValueError('Требуется конечное неотрицательное число')
    try:
        d = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError('Некорректное число') from exc
    if not d.is_finite() or d < 0 or len(d.as_tuple().digits) > 30 or abs(d.as_tuple().exponent) > 16:
        raise ValueError('Недопустимая сумма или точность')
    return Fraction(d)


def packs(value):
    if type(value) is not int or not 0 <= value <= 10**12:
        raise ValueError('Количество физических упаковок должно быть целым')
    return value


def scalar(x):
    """Keep nonterminating monetary quotients exact without covert ledger rounding."""
    if x is None:
        return None
    x = Fraction(x)
    n, d = x.numerator, x.denominator
    twos = fives = 0
    while d % 2 == 0:
        d //= 2
        twos += 1
    while d % 5 == 0:
        d //= 5
        fives += 1
    if d != 1:
        return str(x)
    places = max(twos,fives)
    digits = str(abs(n) * 2**(places-twos) * 5**(places-fives)).zfill(places+1)
    if places:
        digits = (digits[:-places] + '.' + digits[-places:]).rstrip('0').rstrip('.')
    return ('-' if n<0 else '') + digits


def span(pair):
    return [scalar(v) for v in pair] if pair is not None else None


def currency(value):
    if not isinstance(value,str) or not re.fullmatch('[A-Z]{3}',value):
        raise ValueError('Требуется трёхбуквенный валютный базис')
    return value


def concession(term, fraction=False):
    if term is None:
        return None
    if not isinstance(term,dict):
        raise ValueError('Требуется отдельное основание для вычета')
    label(term.get('ref'))
    if set(term) == {'value','ref'}:
        lo = hi = number(term['value'])
    elif set(term) == {'low','high','ref'}:
        lo, hi = number(term['low']), number(term['high'])
    else:
        raise ValueError('Укажите документированную точку или обе границы вычета')
    if lo > hi or (fraction and hi > 1):
        raise ValueError('Некорректный диапазон вычета')
    return lo,hi


def price_terms(payload, sku, year):
    p = payload.get('price')
    if not isinstance(p,dict):
        raise ValueError('Требуется отдельное основание цены производителя')
    if p.get('basis') == 'market_observation':
        fields(p,{'basis','asset_id','observation_id','as_of'})
        import ru_market
        from store import db
        aid, ident = label(p.get('asset_id')), label(p.get('observation_id'))
        with db() as c:
            c.execute('BEGIN')
            row = next((r for r in ru_market._visible(c,aid,ru_market._stamp(p.get('as_of')))
                        if r['id']==ident and r['state']=='active'),None)
        if not row or row['stage'] != 'manufacturer_gross' or row['sku'] != sku:
            raise ValueError('Нужна действующая строка валовой цены производителя по выбранному SKU')
        effective = day(row['effective_date'])
        curr, tax, rate = currency(row['currency']), row['vat_basis'], row['vat_rate']
        gross = None if row['pack_price_low'] is None else tuple(number(row[k]) for k in ('pack_price_low','pack_price_high'))
        pin = {'basis':'market_observation','id':ident,'asset_id':aid,'source_hash':row['source_hash'],
               'source_ref':row['source_ref'],'locator':row['locator'],'version':row['version']}
    elif p.get('basis') == 'scenario_manufacturer_gross':
        fields(p,{'basis','currency','effective_date','price_year','per_pack','vat_basis','vat_rate','ref'})
        effective = day(p.get('effective_date'))
        if type(p.get('price_year')) is not int or p['price_year'] != year:
            raise ValueError('Год цены расходится с периодом продаж')
        curr, tax, rate = currency(p.get('currency')),p.get('vat_basis'),p.get('vat_rate')
        gross = None if p.get('per_pack') is None else (number(p['per_pack']),)*2
        pin = {'basis':p['basis'],'ref':label(p.get('ref'))}
    else:
        raise ValueError('Допустима валовая цена производителя из закреплённой строки или явно заданного сценария')
    if effective.year != year:
        raise ValueError('Год наблюдаемой цены расходится с годом продаж')
    vat = None if rate is None else number(rate)
    if tax not in ('inclusive','exclusive','unknown') or (vat is not None and (vat>1 or tax=='unknown')):
        raise ValueError('Несогласованный базис НДС')
    ex_vat = None
    if gross is not None and (tax=='exclusive' or (tax=='inclusive' and vat is not None)):
        divisor = 1+vat if tax=='inclusive' else 1
        ex_vat = tuple(x/divisor for x in gross)
    discount = concession(payload.get('discount'),True)
    rebate, other = concession(payload.get('rebate')), concession(payload.get('other_tax'))
    reasons = [name for name, value in [('gross_or_vat',ex_vat),('discount',discount),('rebate',rebate),('other_tax',other)] if value is None]
    net = None
    if not reasons:
        # Other taxes and rebates are fixed, post-discount ex-VAT amounts per pack.
        net = (ex_vat[0]*(1-discount[1])-other[1]-rebate[1], ex_vat[1]*(1-discount[0])-other[0]-rebate[0])
        if net[0] < 0:
            raise ValueError('Условия допускают отрицательную чистую цену')
    trace = dict(pin=pin, currency=curr, price_year=year, effective_date=effective.isoformat(),
                 unit='pack', gross=span(gross), vat_basis=tax, vat_rate=scalar(vat), ex_vat=span(ex_vat),
                 discount=payload.get('discount'), rebate=payload.get('rebate'), other_tax=payload.get('other_tax'),
                 net_per_pack=span(net), unknown=reasons)
    return curr, effective, net, trace


def fx_rates(records, curr):
    if not isinstance(records,list) or len(records)>1000:
        raise ValueError('Неверный реестр курсов')
    result = {}
    for q in records:
        fields(q,{'id','effective_date','valuation_date','currency','rub','nominal','ref'})
        key = label(q.get('id'))
        at, target = day(q.get('effective_date')), day(q.get('valuation_date'))
        n, v = number(q.get('nominal')), number(q.get('rub'))
        if key in result or currency(q.get('currency')) != curr or curr == 'RUB' or not n or not v or at > target:
            raise ValueError('Неверный курс, номинал или дата курса')
        label(q.get('ref'))
        result[key] = (target,v/n)
    return result


def event_fx(event, at, curr, quotes):
    k = event.get('fx_id')
    if curr == 'RUB':
        if k is not None:
            raise ValueError('Повторная конвертация рублевой суммы')
        return Fraction(1)
    if k is None:
        return None
    k = label(k)
    if k not in quotes or quotes[k][0] != at:
        raise ValueError('Курс должен относиться к дате этого события')
    return quotes[k][1]


def scaled(pair, n):
    if n == 0:
        return (Fraction(0),Fraction(0))
    return None if pair is None or n is None else (pair[0]*n,pair[1]*n)


def plus(a,b):
    if a is None or b is None:
        return None
    return a[0]+b[0], a[1]+b[1]


def ledger(payload):
    fields(payload,FIELDS)
    sku = label(payload.get('sku'))
    start,end,cut = (day(payload.get(k)) for k in ('period_start','period_end','cash_as_of'))
    if start>end or start.year!=end.year or cut<end or payload.get('unit')!='pack':
        raise ValueError('Требуется один календарный год продаж, физические упаковки и дата сверки оплаты')
    if payload.get('register_basis') != 'complete_for_period':
        raise ValueError('Для сверки необходимы полные регистры движений за период и оплат до даты отсечения')
    label(payload.get('register_ref'))
    curr, effective, net, trace = price_terms(payload,sku,start.year)
    rates = fx_rates(payload.get('fx_quotes',[]),curr)
    lots, orders, sales, events, ids = {}, {}, {}, [], set()
    rawlots = payload.get('lots')
    if not isinstance(rawlots,list) or not 1<=len(rawlots)<=1000:
        raise ValueError('Требуются данные партий')
    for raw in rawlots:
        fields(raw,{'id','opening_consigned','closing_consigned','opening_buyer','closing_buyer','ref'})
        lot = label(raw.get('id'))
        if lot in lots:
            raise ValueError('Повторяется партия')
        label(raw.get('ref'))
        lots[lot] = dict(consigned=packs(raw.get('opening_consigned')),buyer=packs(raw.get('opening_buyer')),
                         closing_consigned=packs(raw.get('closing_consigned')),closing_buyer=packs(raw.get('closing_buyer')))
    raw_events = payload.get('events')
    if not isinstance(raw_events,list) or len(raw_events)>5000:
        raise ValueError('Требуется реестр событий')
    revenue = rub_revenue = (Fraction(0),Fraction(0))
    receipts = rub_cash = Fraction(0)
    totals = {k:0 for k in EVENT_FIELDS if k!='cash'}
    previous = start
    for e in raw_events:
        kind = e.get('kind') if isinstance(e,dict) else None
        if not isinstance(kind,str) or kind not in EVENT_FIELDS:
            raise ValueError('Неверная стадия движения')
        fields(e,{'kind','date','id','lot','ref'}|EVENT_FIELDS[kind])
        ident, lot, at = label(e.get('id')), label(e.get('lot')), day(e.get('date'))
        label(e.get('ref'))
        if ident in ids or lot not in lots or not previous<=at<=(cut if kind=='cash' else end):
            raise ValueError('Проверьте уникальность события, партию, период и очерёдность дат')
        ids.add(ident)
        previous = at
        stock = lots[lot]
        row = dict(e)
        if kind == 'cash':
            sid = label(e.get('sale_id'))
            if sid not in sales or sales[sid]['lot']!=lot or e.get('basis')!='net_ex_tax_settlement' or e.get('currency')!=curr:
                raise ValueError('Платёж должен относиться к продаже этой партии, в её валюте и чистом базисе')
            paid = number(e.get('amount'))
            sales[sid]['cash'] += paid
            if sales[sid]['revenue'] is not None and sales[sid]['cash']>sales[sid]['revenue'][1]:
                raise ValueError('Оплата превышает верхнюю границу чистой суммы продажи')
            receipts += paid
            fx = event_fx(e,at,curr,rates)
            translated = 0 if not paid else (None if fx is None else paid*fx)
            rub_cash = None if translated is None or rub_cash is None else rub_cash+translated
            row.update(net_cash=scalar(paid),net_cash_rub=scalar(translated))
        else:
            q = packs(e.get('packs'))
            totals[kind] += q
            if kind=='order':
                orders[ident] = [lot,q]
            elif kind=='delivery':
                order = orders.get(label(e.get('order_id')))
                if order is None or order[0]!=lot or q>order[1]:
                    raise ValueError('Поставка не подтверждена остатком заказа по этой партии')
                order[1] -= q
                stock['consigned'] += q
            elif kind=='consigned_loss':
                stock['consigned'] -= q
            elif kind=='sale':
                if at<effective:
                    raise ValueError('Основание цены датировано позже продажи')
                stock['consigned'] -= q
                stock['buyer'] += q
                earned = scaled(net,q)
                translated = scaled(earned,event_fx(e,at,curr,rates))
                if earned == (0,0):
                    translated = earned
                revenue, rub_revenue = plus(revenue,earned), plus(rub_revenue,translated)
                sales[ident] = dict(lot=lot,revenue=earned,cash=Fraction(0))
                row.update(net_revenue=span(earned),net_revenue_rub=span(translated))
            else:
                stock['buyer'] -= q
            if min(stock['buyer'],stock['consigned'])<0:
                raise ValueError('Расход превышает остаток у указанного владельца')
        row.update(consigned_after=stock['consigned'],buyer_after=stock['buyer'])
        events.append(row)
    for lot, s in lots.items():
        if s['buyer'] != s['closing_buyer'] or s['consigned'] != s['closing_consigned']:
            raise ValueError('Движения расходятся с наблюдаемым закрывающим остатком партии '+lot)
    outstanding = None
    if revenue is not None:
        outstanding = (sum(max(0,s['revenue'][0]-s['cash']) for s in sales.values()),
                       sum(s['revenue'][1]-s['cash'] for s in sales.values()))
    status = 'unknown' if net is None else ('conditional_point' if net[0]==net[1] else 'conditional_bounds')
    digest = hashlib.sha256(json.dumps([METHOD,payload,trace['pin']],sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    return dict(method=METHOD,receipt_sha256=digest,price_status=status,price=trace,sku=sku,flow_basis='consignment_title_transfer',
                period_start=start.isoformat(),period_end=end.isoformat(),cash_as_of=cut.isoformat(),currency=curr,
                lots=lots,events=events,flow_totals=totals,remaining_orders={k:v[1] for k,v in orders.items()},
                net_revenue=span(revenue),net_revenue_rub=span(rub_revenue),net_cash=scalar(receipts),
                net_cash_rub=scalar(rub_cash),outstanding=span(outstanding),fx_quotes=payload.get('fx_quotes',[]))


def example():
    return dict(sku='PRICE-FIXTURE',unit='pack',period_start='2025-01-01',period_end='2025-01-31',
                cash_as_of='2025-02-28',register_basis='complete_for_period',register_ref='fixture:complete',
                price=dict(basis='scenario_manufacturer_gross',currency='RUB',effective_date='2025-01-01',
                           price_year=2025,per_pack='120',vat_basis='inclusive',vat_rate='.20',ref='fixture:manufacturer-price'),
                discount={'value':0,'ref':'fixture:discount'},rebate={'value':10,'ref':'fixture:rebate'},
                other_tax={'value':0,'ref':'fixture:other-tax'},
                lots=[dict(id='L',opening_consigned=2,closing_consigned=6,opening_buyer=1,closing_buyer=2,ref='fixture:count')],
                events=[dict(id='O',kind='order',lot='L',date='2025-01-03',packs=10,ref='fixture:order'),
                        dict(id='D',kind='delivery',lot='L',date='2025-01-05',packs=8,order_id='O',ref='fixture:delivery'),
                        dict(id='S',kind='sale',lot='L',date='2025-01-10',packs=3,ref='fixture:title'),
                        dict(id='X',kind='consigned_loss',lot='L',date='2025-01-11',packs=1,ref='fixture:loss'),
                        dict(id='C',kind='consumption',lot='L',date='2025-01-15',packs=2,ref='fixture:dispense'),
                        dict(id='P',kind='cash',lot='L',date='2025-02-10',currency='RUB',amount=180,sale_id='S',
                             basis='net_ex_tax_settlement',ref='fixture:net-settlement')],fx_quotes=[])


def reconcile(body):
    if body == {'example':True} and body.get('example') is True:
        fixture = example()
        return dict(ledger(fixture),inputs=fixture)
    return ledger(body)
