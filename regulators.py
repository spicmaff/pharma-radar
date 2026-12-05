"""Refresh a fixed list of regulator publications. Validate before admitting a claim."""
import concurrent.futures
import json
from urllib.parse import urlsplit
from catalog import claim
from research import get,seed
from store import db,snapshot,dump

EMA="https://www.ema.europa.eu/en/documents/overview/"
DOCS=[
 ("capivasertib","EMA",EMA+"truqap-epar-medicine-overview_en.pdf","ЕС","Европейский публичный отчёт по Truqap содержит оценку показания и пользы в ЕС.","Truqap · EPAR medicine overview",b"%PDF-"),
 ("lecanemab","EMA",EMA+"leqembi-epar-medicine-overview_en.pdf","ЕС","Европейский публичный отчёт по Leqembi содержит оценку пользы и ограничений применения в ЕС.","Leqembi · EPAR medicine overview",b"%PDF-"),
 ("donanemab","EMA",EMA+"kisunla-epar-medicine-overview_en.pdf","ЕС","Европейское разрешение на продажу Kisunla выдано 24.09.2025 после повторного рассмотрения.","Kisunla · EPAR medicine overview, заключительный раздел",b"%PDF-"),
 ("lecanemab","PMDA","https://www.pmda.go.jp/files/000267068.pdf","Япония","Японский регулятор опубликовал экспертизу Leqembi. В указателе PMDA первоначальное одобрение датировано сентябрём 2023 года.","PMDA · Review Report, Leqembi; approved products index",b"%PDF-"),
 ("donanemab","PMDA","https://www.pmda.go.jp/files/000275604.pdf","Япония","В указателе PMDA одобрение Kisunla в Японии датировано сентябрём 2024 года.","PMDA · Review Report, Kisunla; approved products index",b"%PDF-"),
 ("lecanemab","NMPA","https://english.nmpa.gov.cn/2024-01/09/c_986529.htm","Китай","Национальный регулятор сообщил о допуске Leqembi на китайский рынок. Публикация датирована 09.01.2024.","NMPA · Lecanemab Injection Approved for Marketing, 2024-01-09",b"Lecanemab Injection Approved for Marketing")]

PMDA_POLICY = "https://www.pmda.go.jp/english/0013.html"
PMDA_REPORT_RIGHTS = "https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html"
JRCT_POLICY = "https://jrct.mhlw.go.jp/en-top"

# Two pre-existing stage snapshots. Keep their citations and content addresses usable for historical verification.
ARCHIVED_PMDA_REVIEWS = {
    "2b108f9184b122a72dea06a5eec6d2c93764f96b7c3d1ade12f4291a02c953f7": "https://www.pmda.go.jp/files/000267068.pdf",
    "f5e87627ad1136dc19eb26dd13f5f5474f660051e094cd6820a5cb6ec8593634": "https://www.pmda.go.jp/files/000275604.pdf",
}


def _belongs(host, domain):
    return host == domain or host.endswith("." + domain)


def acquisition_policy(source, url):
    """Source-specific restrictions take precedence over an ordinary network allowlist."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if source == "PMDA" or _belongs(host, "pmda.go.jp"):
        return dict(status="automated_download_prohibited", policy_url=PMDA_POLICY,
                    locator="Notes on Downloading Information; automated crawling and download applications",
                    reason="PMDA запрещает автоматизированное скачивание. Доступна ссылка на первоисточник.")
    if source == "jRCT" or _belongs(host, "jrct.mhlw.go.jp"):
        return dict(status="automated_organizational_download_prohibited", policy_url=JRCT_POLICY,
                    locator="Important Notice Regarding the Use of Data",
                    reason="jRCT ограничивает автоматизированное скачивание рамками личного использования.")
    if _belongs(host, "cde.org.cn") or _belongs(host, "chinadrugtrials.org.cn"):
        return dict(status="permission_unverified", policy_url=None, locator="sources.json#DISC-10",
                    reason="Для этого канала CDE разрешение на программное получение данных не подтверждено.")
    return None


def raw_snapshot_restriction(connection, digest):
    """Return the original report link when raw redistribution lacks clearance."""
    if digest in ARCHIVED_PMDA_REVIEWS:
        return ARCHIVED_PMDA_REVIEWS[digest]
    # A later version at either report address may have different contents and SHA.
    for (url,) in connection.execute("SELECT url FROM observation WHERE hash=?", (digest,)):
        parsed = urlsplit(url)
        if _belongs((parsed.hostname or "").lower().rstrip("."), "pmda.go.jp"):
            for original in ARCHIVED_PMDA_REVIEWS.values():
                if parsed.path == urlsplit(original).path:
                    return original
    return None


def capture(row):
    aid,source,url,label,statement,locator,marker=row
    restriction = acquisition_policy(source, url)
    if restriction:
        result = dict(asset=aid, source=source, url=url, captured=False, changed=False,
                      error=restriction["reason"], source_policy=restriction)
        for digest, original in ARCHIVED_PMDA_REVIEWS.items():
            if original == url:
                result["archive_reference"] = dict(sha256=digest, locator=locator, raw_reuse="not_cleared",
                    rights_url=PMDA_REPORT_RIGHTS, rights_locator="Review Reports: Drugs, introductory rights notice")
        return result
    try:
        r=get(url)
        if marker not in r.content:raise ValueError("Источник вернул иную страницу")
        mime='application/pdf' if marker==b'%PDF-' else 'text/html'
        with db(True) as c:
            oid,changed=snapshot(c,aid,source,url,r.content,mime,dict(label=label,locator=locator))
            fields=json.loads(c.execute("SELECT payload FROM asset WHERE id=?",(aid,)).fetchone()[0])
            updated=[x for x in fields['claims'] if x['url']!=url]+[claim(label,statement,url,locator)]
            if sorted(updated,key=lambda x:x['url'])!=sorted(fields['claims'],key=lambda x:x['url']):
                fields['claims']=updated
                c.execute("UPDATE asset SET payload=?,revision=revision+1 WHERE id=?",(dump(fields),aid))
        return dict(asset=aid,source=source,captured=True,changed=changed)
    except Exception as e:return dict(asset=aid,source=source,captured=False,error=str(e))
if __name__=="__main__":
    seed()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for record in pool.map(capture,DOCS): print(json.dumps(record,ensure_ascii=False),flush=True)

