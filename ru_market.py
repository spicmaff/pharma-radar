"""Russian market evidence by source line and SKU, with point-in-time CBR conversion."""
import csv
import datetime as dt
import io
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode, urlsplit

UTC = dt.timezone.utc
CBR_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
CBR_TERMS = "https://cbr.ru/about/"
STAGES = {"notice", "bid", "contract", "delivery", "acceptance", "invoice", "payment",
          "retail_listing", "registered_ceiling", "manufacturer_gross"}
UNITS = {"mg", "tablet", "pack"}
FIELDS = {"chain_id", "line_id", "document_id", "stage", "sku", "unit", "quantity",
          "price_low", "price_high", "total_rub", "currency", "strength_mg", "units_per_pack",
          "effective_date", "source_ref", "source_hash", "locator", "payer", "vat_basis",
          "vat_rate", "version", "state", "event_ref", "region"}
PUBLIC_KEY = "akdayna_moscow_20261203"
RETAIL_URL = "https://star-apteka.ru/product/akdayna-tb-p-p-o-200mg-64"
RETAIL_AT = "2026-12-03T23:17:44.613308+00:00"
EIS_URL = "https://zakupki.gov.ru/epz/order/notice/zk20/view/common-info.html?regNumber=0139200000126015166"
RETAIL = dict(chain_id="retail-star-akdayna", line_id="1", document_id="listing-20261203",
              stage="retail_listing", sku="Акдайна 200 мг №64", unit="pack", quantity=None,
              price_low="139000", price_high="139000", currency="RUB", strength_mg="200", units_per_pack=64,
              effective_date="2026-12-03", source_ref=RETAIL_URL,
              source_hash="aae10f6bbfc3edc43a220af06dcf983e1303cbf064d47e157ee7771e1a8382e0",
              locator="Карточка товара / товарная фасовка и указанная цена в рублях, Москва",
              payer="retail", region="Москва", vat_basis="unknown", vat_rate=None, version=1, state="active")


def _stamp(value=None):
    if value is None:
        return dt.datetime.now(UTC)
    if not isinstance(value, str):
        raise ValueError("Ожидается ISO дата или время")
    if len(value)==10:
        return dt.datetime.combine(dt.date.fromisoformat(value), dt.time.max, UTC)
    parsed=dt.datetime.fromisoformat(value.replace("Z","+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("В timestamp необходим часовой пояс")
    return parsed.astimezone(UTC)


def _identifier(value, label, size=160):
    if not isinstance(value,str) or not value.strip() or len(value)>size or any(ord(v)<32 for v in value):
        raise ValueError(f"Некорректное поле {label}")
    return value.strip()


def _decimal(value, name, optional=False, low=0, high=10**16):
    if value is None and optional:
        return None
    if isinstance(value,bool) or len(str(value))>40:
        raise ValueError(f"Некорректное число {name}")
    try:
        n=Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"Некорректное число {name}") from exc
    if not n.is_finite() or not low<=n<=high or n.as_tuple().exponent < -12:
        raise ValueError(f"Значение вне границ {name}")
    return n


def _s(n):
    if n is None:return None
    value=format(n,"f")
    if "." in value:value=value.rstrip("0").rstrip(".")
    return value or "0"


def _dump(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _present(c, table):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone())


def _init(c):
    # Execute individual statements to preserve the calling transaction, including rollbacks of failed batches.
    c.execute("""CREATE TABLE IF NOT EXISTS ru_market_line(
        id TEXT PRIMARY KEY,asset TEXT NOT NULL REFERENCES asset(id),series TEXT NOT NULL,version INTEGER NOT NULL,
        effective TEXT NOT NULL,captured TEXT NOT NULL,body TEXT NOT NULL,UNIQUE(asset,series,version))""")
    c.execute("""CREATE TABLE IF NOT EXISTS ru_market_receipt(
        request_id TEXT PRIMARY KEY,request_hash TEXT NOT NULL,result TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS ru_cbr_quote(
        id TEXT PRIMARY KEY,requested TEXT NOT NULL,effective TEXT NOT NULL,currency TEXT NOT NULL,nominal INTEGER NOT NULL,
        value TEXT NOT NULL,raw_hash TEXT NOT NULL REFERENCES snapshot(hash),url TEXT NOT NULL,captured TEXT NOT NULL,
        UNIQUE(requested,currency,raw_hash))""")
    c.execute("CREATE INDEX IF NOT EXISTS ru_line_lookup ON ru_market_line(asset,series,version)")
    c.execute("CREATE INDEX IF NOT EXISTS ru_quote_lookup ON ru_cbr_quote(currency,effective,captured)")


def _convert_units(row):
    """Fractional packs describe unit equivalence; dispense/physical rounding is not implied."""
    unit=row["unit"]
    size=_decimal(row.get("units_per_pack"),"units_per_pack",True,low=1)
    strength=_decimal(row.get("strength_mg"),"strength_mg",True,low=Decimal("0.000000000001"))
    per_pack={"pack":Decimal(1),"tablet":size,"mg":size*strength if size and strength else None}[unit]
    qty=_decimal(row.get("quantity"),"quantity",True)
    lo=_decimal(row.get("price_low"),"price_low",True)
    hi=_decimal(row.get("price_high"),"price_high",True)
    stated=_decimal(row.get("total_rub"),"total_rub",True)
    if stated is not None and qty is not None and lo is not None and not (
        qty*lo-Decimal(".01")<=stated<=qty*hi+Decimal(".01")):
        raise ValueError("Сумма строки расходится с количеством и диапазоном цены")
    return dict(units_per_normalized_pack=_s(per_pack), pack_equivalents=_s(qty/per_pack if qty is not None and per_pack else None),
                pack_price_low=_s(lo*per_pack if lo is not None and per_pack else None),
                pack_price_high=_s(hi*per_pack if hi is not None and per_pack else None),
                line_value_low=_s(stated if stated is not None else qty*lo if qty is not None and lo is not None else None),
                line_value_high=_s(stated if stated is not None else qty*hi if qty is not None and hi is not None else None))


def _normalize(raw):
    if not isinstance(raw,dict) or set(raw)-FIELDS:
        raise ValueError("Неизвестный столбец. Допустимы только типизированные поля строки.")
    row = {k:_identifier(raw.get(k),k,500 if k in {"source_ref","locator"} else 160)
           for k in ("chain_id","line_id","document_id","stage","sku","unit","effective_date","source_ref","locator","payer")}
    if row["stage"] not in STAGES or row["unit"] not in UNITS:
        raise ValueError("Неизвестная стадия или единица")
    if row["source_ref"].startswith(("http:","https:")):
        parsed=urlsplit(row["source_ref"])
        if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Допустим HTTPS-локатор без учётных данных")
    row["region"]=_identifier(raw.get("region") or "unknown","region")
    row["event_ref"]=_identifier(raw.get("event_ref") or row["document_id"],"event_ref")
    row["source_hash"]=str(raw.get("source_hash") or "").lower()
    if not re.fullmatch(r"[a-f0-9]{64}",row["source_hash"]):
        raise ValueError("Требуется SHA-256 исходной версии")
    row["effective_date"]=dt.date.fromisoformat(row["effective_date"]).isoformat()
    row["version"]=raw.get("version",1)
    if type(row["version"]) is not int or not 1<=row["version"]<=100000:
        raise ValueError("Требуется целая версия строки")
    row["state"]=raw.get("state","active")
    if row["state"] not in {"active","void"}:raise ValueError("Состояние должно быть active или void")
    row["currency"]=raw.get("currency","RUB")
    if row["currency"]!="RUB":raise ValueError("Строки российского рынка вводятся в рублях")
    row["vat_basis"]=raw.get("vat_basis","unknown")
    if row["vat_basis"] not in {"inclusive","exclusive","unknown"}:raise ValueError("Неизвестная база НДС")
    rate=_decimal(raw.get("vat_rate"),"vat_rate",True,high=1)
    if rate is not None and row["vat_basis"]=="unknown":raise ValueError("Уточните базу НДС или оставьте ставку неизвестной")
    row["vat_rate"]=_s(rate)
    size=raw.get("units_per_pack")
    if size is not None and (type(size) is not int or not 1<=size<=100000):
        raise ValueError("units_per_pack должно быть положительным целым")
    row["units_per_pack"]=size
    for k in ("quantity","price_low","price_high","total_rub","strength_mg"):
        row[k]=_s(_decimal(raw.get(k),k,True))
    if (row["price_low"] is None)!=(row["price_high"] is None) or (
            row["price_low"] is not None and Decimal(row["price_low"])>Decimal(row["price_high"])):
        raise ValueError("Укажите обе упорядоченные границы цены или ни одной")
    if row["state"]=="active" and not any(row[k] is not None for k in ("quantity","price_low","total_rub")):
        raise ValueError("Не задана ни одна наблюдаемая величина")
    row.update(_convert_units(row))
    return row


def _csv_rows(text):
    if not isinstance(text,str) or not text or len(text.encode())>48000:
        raise ValueError("Требуется CSV UTF-8 до 48 КБ")
    header=text.lstrip("\ufeff").splitlines()[0]
    delim=";" if ";" in header else ","
    reader=csv.DictReader(io.StringIO(text.lstrip("\ufeff")),delimiter=delim,strict=True)
    if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames) or set(reader.fieldnames)-FIELDS:
        raise ValueError("Некорректный заголовок CSV")
    try:
        rows=[]
        for r in reader:
            if len(rows)>=50 or None in r:raise ValueError("Некорректная или слишком большая таблица")
            row={k:v for k,v in r.items() if v not in (None,"")}
            for k in ("version","units_per_pack"):
                if k in row:
                    if not re.fullmatch(r"[0-9]+",row[k]):raise ValueError("Неизвестный целый формат CSV")
                    row[k]=int(row[k])
            if delim==";":
                for k in ("price_low","price_high","total_rub","quantity","strength_mg","vat_rate"):
                    if k in row and "," in row[k]:
                        row[k]=row[k].replace(",",".")
            rows.append(row)
        return rows
    except csv.Error as exc:
        raise ValueError("Некорректный CSV") from exc


def import_lines(c, params):
    """Apply one idempotent batch inside store.db(True). No supplied source URL is fetched."""
    from store import Conflict
    if not isinstance(params,dict) or set(params)-{"asset_id","key","rows","csv","public_record"}:
        raise ValueError("Неизвестное поле пакетного ввода")
    aid=_identifier(params.get("asset_id"),"asset_id")
    key=_identifier(params.get("key"),"key")
    if not c.execute("SELECT 1 FROM asset WHERE id=?",(aid,)).fetchone():raise ValueError("Неизвестный актив")
    public=params.get("public_record")
    if public is not None:
        if public!=PUBLIC_KEY or aid!="capivasertib" or "rows" in params or "csv" in params:raise ValueError("Неизвестный публичный пример")
        source=[RETAIL]
        basis="verified_retail_listing"
    else:
        if "csv" in params and "rows" in params:raise ValueError("Используйте один формат ввода")
        source=_csv_rows(params["csv"]) if "csv" in params else params.get("rows")
        basis="operator_document_projection"
    if not isinstance(source,list) or not 1<=len(source)<=50:raise ValueError("Пакет должен включать 1–50 строк")
    normalized=[_normalize(r) for r in source]
    request_hash=_sha(_dump([aid,public,normalized]).encode())
    _init(c)
    old=c.execute("SELECT request_hash,result FROM ru_market_receipt WHERE request_id=?",(key,)).fetchone()
    if old:
        # Early pilot receipts predate two optional attribution fields; replay those exact inputs.
        compatible_hashes={request_hash}
        if public or all("region" not in v for v in source):
            without_region=[{k:v for k,v in r.items() if k!="region"} for r in normalized]
            compatible_hashes.add(_sha(_dump([aid,public,without_region]).encode()))
            if public or all("event_ref" not in v for v in source):
                old_schema=[{k:v for k,v in r.items() if k!="event_ref"} for r in without_region]
                compatible_hashes.add(_sha(_dump([aid,public,old_schema]).encode()))
        if old[0] not in compatible_hashes:raise Conflict("Ключ повтора привязан к другому пакету")
        return json.loads(old[1])
    captured=_stamp().isoformat()
    result=[]
    for r in sorted(normalized,key=lambda item:item["version"]):
        series=_sha(_dump([r[k] for k in ("chain_id","line_id","stage","document_id")]).encode())
        body=_dump(dict(r,source_basis=basis))
        row_id=_sha(_dump([aid,series,r["version"],body]).encode())
        prev=c.execute("SELECT id,version,body FROM ru_market_line WHERE asset=? AND series=? ORDER BY version DESC LIMIT 1",
                       (aid,series)).fetchone()
        same=c.execute("SELECT id,body FROM ru_market_line WHERE asset=? AND series=? AND version=?",(aid,series,r["version"])).fetchone()
        if same:
            if same[0]!=row_id and _dump(_with_defaults(json.loads(same[1])))!=body:
                raise Conflict("Различное содержание одной версии строки")
            result.append(dict(id=same[0],created=False))
            continue
        if r["version"]!=(prev[1]+1 if prev else 1):
            raise Conflict("Не совпадает ожидаемая версия строки")
        # A document page/line cannot be cloned into another purchase line under a new ID.
        for other_series,encoded in c.execute("SELECT DISTINCT series,body FROM ru_market_line WHERE asset=?",(aid,)):
            other=json.loads(encoded)
            if series!=other_series and all(r[k]==other[k] for k in ("source_hash","locator","stage")):
                raise Conflict("Локатор и хеш уже учтены в другой строке")
        c.execute("INSERT INTO ru_market_line VALUES(?,?,?,?,?,?,?)",
                  (row_id,aid,series,r["version"],r["effective_date"],captured,body))
        result.append(dict(id=row_id,created=True))
    out=dict(asset_id=aid,records=result,created=sum(r["created"] for r in result))
    c.execute("INSERT INTO ru_market_receipt VALUES(?,?,?)",(key,request_hash,_dump(out)))
    return out


def _with_defaults(row):
    row.setdefault("event_ref",row["document_id"])
    fallback="Москва" if row.get("source_basis")=="verified_retail_listing" and row.get("source_hash")==RETAIL["source_hash"] else "unknown"
    row.setdefault("region",fallback)
    return row


def _visible(c, aid, cutoff):
    if not _present(c,"ru_market_line"):return []
    sql="SELECT id,asset,series,version,captured,body FROM ru_market_line WHERE effective<=? AND captured<=?"
    args=[cutoff.date().isoformat(),cutoff.isoformat()]
    if aid:
        sql+=" AND asset=?"
        args.append(aid)
    rows={}
    for row_id,asset,series,version,captured,body in c.execute(sql+" ORDER BY version",args):
        rows[(asset,series)] = dict(_with_defaults(json.loads(body)),id=row_id,asset_id=asset,captured=captured)
    return sorted(rows.values(),key=lambda r:(r["effective_date"],r["id"]),reverse=True)


def _quote_dict(row):
    ids=("id","requested_date","effective_date","currency","nominal","value_rub","raw_hash","source_url","captured")
    quote=dict(zip(ids,row))
    quote.update(unit_rate_rub=_s(Decimal(quote["value_rub"])/quote["nominal"]),attribution="Банк России",
                 policy_url=CBR_TERMS)
    return quote


def parse_quotes(payload, requested, currencies):
    if not isinstance(payload,bytes) or len(payload)>150000 or b"<!ENTITY" in payload.upper():raise ValueError("Неверный ответ ЦБ РФ")
    try:root=ET.fromstring(payload)
    except ET.ParseError as exc:raise ValueError("Неверный XML Банка России") from exc
    if root.tag!="ValCurs":raise ValueError("Неверный корневой элемент ЦБ РФ")
    effective=dt.datetime.strptime(root.get("Date") or "","%d.%m.%Y").date()
    if effective>requested:raise ValueError("ЦБ РФ вернул курс с будущей датой действия")
    quotes={}
    for row in root.findall("Valute"):
        code=row.findtext("CharCode")
        if code not in currencies:continue
        if code in quotes:raise ValueError("Повтор валюты в источнике")
        nominal=int(row.findtext("Nominal") or "0")
        value=_decimal((row.findtext("Value") or "").replace(",","."),"value_rub",low=Decimal(".000000000001"))
        if not 1<=nominal<=1_000_000:raise ValueError("Неверный номинал ЦБ РФ")
        quotes[code]=(nominal,_s(value))
    return effective,quotes


def capture_fx(params, *, fetch=None):
    from store import db
    if not isinstance(params,dict) or set(params)-{"date","currencies"}:raise ValueError("Неизвестный параметр запрашиваемого курса")
    date=dt.date.fromisoformat(_identifier(params.get("date"),"date",10))
    if date>dt.datetime.now(UTC).date():raise ValueError("Будущий курс не опубликован")
    currencies=params.get("currencies",["USD","CNY","JPY"])
    if not isinstance(currencies,list) or not 1<=len(currencies)<=10 or any(not isinstance(x,str) or
        not re.fullmatch("[A-Z]{3}",x) or x=="RUB" for x in currencies):raise ValueError("Укажите 1–10 кодов иностранных валют ISO")
    codes=sorted(set(currencies))
    url=CBR_URL+"?"+urlencode({"date_req":date.strftime("%d/%m/%Y")})
    try:
        if fetch is None:
            import httpx
            with httpx.stream("GET",url,timeout=httpx.Timeout(20,connect=7),headers={"User-Agent":"PharmaRadar/2 public FX metadata"}) as reply:
                reply.raise_for_status()
                raw=bytearray()
                for b in reply.iter_bytes():
                    raw.extend(b)
                    if len(raw)>150000:raise ValueError("Превышен размер XML ЦБ РФ")
                body=bytes(raw)
        else:body=fetch(url)
        effective,values=parse_quotes(body,date,codes)
    except Exception as exc:
        return dict(state="unavailable",quotes=[],source_url=url,missing=codes,error=f"{type(exc).__name__}: {str(exc)[:220]}",requests=1)
    digest=_sha(body)
    with db(True) as c:
        _init(c)
        c.execute("INSERT OR IGNORE INTO snapshot VALUES(?,?,?)",(digest,body,"application/xml"))
        out=[]
        for code,(nominal,value) in values.items():
            ident=_sha(_dump([date.isoformat(),code,digest]).encode())
            c.execute("INSERT OR IGNORE INTO ru_cbr_quote VALUES(?,?,?,?,?,?,?,?,?)",(
                ident,date.isoformat(),effective.isoformat(),code,nominal,value,digest,url,_stamp().isoformat()))
            out.append(_quote_dict(c.execute("SELECT * FROM ru_cbr_quote WHERE id=?",(ident,)).fetchone()))
    missing=sorted(set(codes)-set(values))
    return dict(state="partial" if missing else "complete",quotes=out,source_url=url,missing=missing,requests=1,
                requested_date=date.isoformat(),effective_date=effective.isoformat(),raw_sha256=digest)


def _totals(rows, key):
    vals=[r[key] for r in rows]
    return None if any(v is None for v in vals) else _s(sum((Decimal(v) for v in vals),Decimal(0)))


def _chains(rows):
    groups={}
    for r in rows:
        if r["state"]=="void":continue
        key=(r["asset_id"],r["chain_id"],r["line_id"],r["sku"],r["payer"],r["region"])
        groups.setdefault(key,{}).setdefault(r["stage"],[]).append(r)
    result=[]
    for (aid,chain,line,sku,payer,region),stages in groups.items():
        buckets={}
        for stage,events in stages.items():
            by_ref={}
            inconsistent=False
            for r in events:
                prev=by_ref.get(r["event_ref"])
                if prev and any(prev[k]!=r[k] for k in ("quantity","unit","price_low","price_high","total_rub","vat_basis","vat_rate","units_per_pack","strength_mg")):
                    inconsistent=True
                by_ref[r["event_ref"]]=r
            primary=list(by_ref.values())
            alternate=len(primary)>1 and stage in {"bid","notice","contract","registered_ceiling","retail_listing","manufacturer_gross"}
            packs, low, high=(_totals(primary,k) for k in ("pack_equivalents","line_value_low","line_value_high"))
            compatible=not (alternate or inconsistent) and len({(r["vat_basis"],r["vat_rate"],r["strength_mg"],r["units_per_pack"]) for r in events})==1
            buckets[stage]=dict(rows=len(events),row_ids=[r["id"] for r in events],pack_equivalents=packs if compatible else None,
                                value_low=low if compatible else None,value_high=high if compatible else None,
                                weighted_pack_price_low=_s(Decimal(low)/Decimal(packs)) if compatible and low is not None and packs and Decimal(packs)>0 else None,
                                weighted_pack_price_high=_s(Decimal(high)/Decimal(packs)) if compatible and high is not None and packs and Decimal(packs)>0 else None,
                                compatible=compatible, unique_event_refs=len(primary),
                                duplicates_excluded=len(events)-len(primary), alternative_documents=alternate,
                                conflicting_records=inconsistent)
        result.append(dict(asset_id=aid,chain_id=chain,line_id=line,sku=sku,payer=payer,region=region,stages=buckets))
    return result


def market_view(c, params=None):
    params={} if params is None else params
    if not isinstance(params,dict) or set(params)-{"asset_id","as_of","stage","sku","region"}:raise ValueError("Неизвестный фильтр рынка")
    aid=params.get("asset_id")
    if aid:aid=_identifier(aid,"asset_id")
    cutoff=_stamp(params.get("as_of"))
    rows=[r for r in _visible(c,aid,cutoff) if all(not params.get(k) or params[k]==r[k] for k in ("stage","sku","region"))]
    fx=[]
    if _present(c,"ru_cbr_quote"):
        fx=[_quote_dict(r) for r in c.execute("SELECT * FROM ru_cbr_quote WHERE captured<=? ORDER BY effective DESC,currency,captured DESC LIMIT 100",
                                             (cutoff.isoformat(),))]
    refs=[]
    if aid in (None,"","capivasertib") and cutoff>=_stamp(RETAIL_AT):
        refs=[dict(url=RETAIL_URL,state="verified_retail_listing",reason="Цена предложения для самовывоза. Сделка, оплата и НДС неизвестны.",
                   terms_url="https://star-apteka.ru/booking-rules",captured=RETAIL_AT),
              dict(url=EIS_URL,state="reference_only",reason="Извещение 0139200000126015166. Защищённое соединение с первичным источником не прошло проверку сертификата. Цена заключённого контракта неизвестна.")]
    return dict(asset_id=aid,as_of=cutoff.isoformat(),observations=rows,chains=_chains(rows),fx=fx,references=refs,
                public_record=PUBLIC_KEY if refs else None,template=dict(RETAIL) if refs else {
                    k:RETAIL[k] if k in {"currency","stage","unit","version","state","vat_basis"} else None for k in RETAIL},
                stages=sorted(STAGES),units=sorted(UNITS),market_volume=None,manufacturer_net=None)


def valuation(c, params):
    if not isinstance(params,dict):raise ValueError("Ожидается объект")
    kind=params.get("kind")
    cutoff=_stamp(params.get("as_of"))
    if kind=="license_upfront":
        if set(params)-{"kind","as_of","asset_id","amount_low","amount_high","currency","fx_id","basis","source_ref","valuation_date"}:
            raise ValueError("Неизвестный параметр upfront")
        lo=_decimal(params.get("amount_low"),"amount_low")
        hi=_decimal(params.get("amount_high"),"amount_high")
        if hi<lo:raise ValueError("Обратный диапазон upfront")
        code=_identifier(params.get("currency"),"currency",3)
        basis=params.get("basis")
        if basis not in {"scenario","term_sheet","contract"}:raise ValueError("Укажите основание суммы upfront")
        ref=_identifier(params.get("source_ref"),"source_ref",500)
        quote=None
        if code=="RUB":
            factor=Decimal(1)
        else:
            if not re.fullmatch("[A-Z]{3}",code):raise ValueError("Неверный код валюты")
            quote_row=(c.execute("SELECT * FROM ru_cbr_quote WHERE id=? AND currency=? AND captured<=?",
                                 (params.get("fx_id"),code,cutoff.isoformat())).fetchone() if _present(c,"ru_cbr_quote") else None)
            if not quote_row:
                return dict(kind=kind,state="needs_fx",reason="Нужна наблюдаемая версия курса по валюте и срезу.",low_rub=None,high_rub=None)
            quote=_quote_dict(quote_row)
            if params.get("valuation_date") and dt.date.fromisoformat(params["valuation_date"]).isoformat()!=quote["requested_date"]:
                raise ValueError("Запрошенная дата FX не совпадает с датой оценки")
            factor=Decimal(quote["value_rub"])/quote["nominal"]
        return dict(kind=kind,state="converted" if basis!="scenario" else "conditional_estimate",
                    low_rub=_s(lo*factor),high_rub=_s(hi*factor),currency=code,quote=quote,amount_basis=basis,source_ref=ref,
                    reason="Рублёвый эквивалент введённой суммы. Основание лицензионной цены и платежа проверяется отдельно.",
                    rights_price_verified=False,formula="foreign_amount × rate_rub / nominal")
    if kind!="manufacturer_net" or set(params)-{"kind","as_of","observation_id","discount","discount_source","asset_id"}:
        raise ValueError("Неизвестный вид или параметр оценки")
    ident=_identifier(params.get("observation_id"),"observation_id")
    row=next((r for r in _visible(c,params.get("asset_id"),cutoff) if r["id"]==ident and r["state"]=="active"),None)
    base=dict(kind=kind,low_rub=None,high_rub=None,observation_id=ident)
    if not row or row["stage"]!="manufacturer_gross":
        return dict(base,state="unidentified",reason="Нужен источник собственной валовой цены реализации производителя по SKU.")
    if row["pack_price_low"] is None or row["vat_basis"]=="unknown" or (row["vat_basis"]=="inclusive" and row["vat_rate"] is None):
        return dict(base,state="unidentified",reason="Нужны цена за упаковку и подтверждённая база НДС.")
    if params.get("discount") is None or not params.get("discount_source"):
        return dict(base,state="needs_discount",reason="Требуются явная скидка производителя и её основание.")
    discount=_decimal(params["discount"],"discount",high=1)
    ref=_identifier(params["discount_source"],"discount_source",500)
    vat=Decimal(row["vat_rate"]) if row["vat_basis"]=="inclusive" else Decimal(0)
    factor=(1-discount)/(1+vat)
    base.update(low_rub=_s(Decimal(row["pack_price_low"])*factor),high_rub=_s(Decimal(row["pack_price_high"])*factor))
    return dict(base,state="conditional_estimate",sku=row["sku"],discount_source=ref,discount=_s(discount),
                reason="Расчёт за упаковку по исходной цене производителя и указанной скидке.",
                formula="manufacturer_gross_per_pack / (1 + applicable_VAT) × (1 − explicit_discount)")
