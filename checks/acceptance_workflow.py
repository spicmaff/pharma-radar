"""Replay the ordinary Ask UI on a frozen CT.gov selection with two cold data roots.

Run with the service interpreter. --browser-python names a separate Playwright
interpreter if needed. The archive is read-only. The receipts directory receives
both downloaded reports, their input fingerprints and the measured comparison.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import ExitStack
from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).resolve()
BASELINE = "3fbea5708ae8479d9380c1bef1e36cc3"
INPUT_HASH = "ebdc8b71cdbafb5407603edce517bb7a0f494757962fdd335c0691d753d39291"


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def publish_file(source, destination):
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        shutil.copyfile(source, temp)
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def runtime_sources():
    files = [p for p in ROOT.iterdir() if p.suffix in (".py", ".json", ".mjs")
             and not p.name.startswith("test_")]
    for directory in ("static", "domain", "core", "methods", "fixtures", "policies"):
        files.extend(p for p in (ROOT / directory).rglob("*")
                     if p.is_file() and p.suffix in (".py", ".html", ".js", ".css", ".csv", ".json"))
    return sorted(files)


def build_fingerprint():
    return digest({str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in runtime_sources()})


def freeze_build(destination):
    before = build_fingerprint()
    for source in [*runtime_sources(), SCRIPT]:
        target = destination / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    require(before == build_fingerprint(), "The build changed during snapshot capture; rerun")
    return before


class Snapshot:
    def __init__(self, source):
        self.question_path = source / "questions" / (BASELINE + ".json")
        self.question = read(self.question_path)
        self.ledger = source / "decisions-v5" / BASELINE
        self.status = read(self.ledger / "status.json")
        q = self.question
        require(q["id"] == BASELINE and digest(q["items"]) == self.status["hash"] == INPUT_HASH,
                "Frozen question or selection differs from the accepted input hash")
        require(self.status["state"] == "done" and self.status["done"] == self.status["total"] == 50,
                "Incomplete reference ledger")
        cutoff = q["params"]["end"]
        self.papers = {}
        self.trials = {}
        for row in self.status["rows"]:
            key = row["key"]
            require(re.fullmatch(r"[a-f0-9]{18}", key), "Invalid archived key")
            card = read(self.ledger / (key + ".json"))
            require(card["key"] == key and card["input_hash"] == INPUT_HASH, "Stale reference card")
            scope = (card["name"].casefold(), tuple(card["ncts"]), tuple(card["conditions"]), cutoff)
            require(scope not in self.papers, "Ambiguous archived literature search")
            self.papers[scope] = card["papers"]
        for nct in {it["nct"] for it in q["items"] if it.get("nct")}:
            path = source / "decisions-v5/cache/trial" / (digest([nct, cutoff]) + ".json")
            trial = read(path)
            require(trial.get("nct") == nct and trial.get("cutoff") == cutoff, "Stale clinical cache")
            require(not trial.get("updated") or trial["updated"] <= cutoff, "Clinical data beyond cutoff")
            self.trials[nct] = trial

    def manifest(self):
        return dict(run=BASELINE, input_hash=INPUT_HASH, archive_version=self.status["version"],
                    study_hashes={k: digest(v) for k, v in sorted(self.trials.items())},
                    paper_projections=digest(sorted((list(k), v) for k, v in self.papers.items())),
                    national_hash=digest(self.question["national14"]))

    def local_adapters(self, stack, misses):
        import cn14, decision_clinic, decision_geo, decision_hub, decision_industry, national14
        scope = self.question["params"]

        def discover(**arguments):
            from query_indications import canonical
            require(all(arguments.get(k) == v for k, v in scope.items() if k != "text")
                    and canonical(arguments.get("text")) == canonical(scope["text"])
                    and bool(canonical(scope["text"])), "Question scope drift")
            rows = deepcopy(self.question["items"])
            return dict(items=[r for r in rows if r["kind"] != "unknown"],
                        unknown=[r for r in rows if r["kind"] == "unknown"],
                        matched=self.question["known"], unknown_count=self.question["unknown_count"],
                        coverage=deepcopy(self.question["coverage"]), notes=[])

        def fetch_study(nct, cutoff, version_hint=None):
            require(cutoff == scope["end"], "Unexpected cutoff")
            trial = self.trials[nct]
            if version_hint:
                require(version_hint == decision_hub.study_hint(self.question["items"], nct),
                        "Archived protocol version differs from discovery")
            return deepcopy(trial)

        def literature(name, ncts, conditions, cutoff, *, scope=None):
            if scope is not None:
                require(scope["candidate"]["name"].casefold() == name.casefold()
                        and scope["ncts"] == ncts and scope["conditions"] == conditions
                        and scope["query"]["end"] == cutoff, "Literature handoff differs from its request")
            key = (name.casefold(), tuple(ncts), tuple(conditions), cutoff)
            if key in self.papers:
                return deepcopy(self.papers[key])
            # decision_papers queries a sorted NCT union (up to six) and tests
            # any of the first sixteen condition phrases. Reordering complete,
            # uncapped inputs preserves that query. Its protocol-only fallback
            # examines the first three NCTs in order, so it is never reused here.
            if len(ncts) <= 6 and len(conditions) <= 16:
                equivalent = [p for (term, ns, cs, day), p in self.papers.items()
                              if term == key[0] and day == cutoff and p["status"] in ("ok", "empty")
                              and sorted(ns) == sorted(ncts) and sorted(cs) == sorted(conditions)]
                if len(equivalent) == 1:
                    result = deepcopy(equivalent[0])
                    for record in result.get("papers", []):
                        if "condition_matches" in record:
                            record["condition_matches"].sort(key=conditions.index)
                    return result
            misses.append([name, "no equivalent archived search scope"])
            return dict(decision_hub.failed("В архиве отсутствует запрос с этим охватом."), papers=[])

        def national_feed(record):
            def fetch(start, end):
                require([start, end] == [scope["start"], scope["end"]], "Unexpected national window")
                return deepcopy(record)
            return fetch

        stack.enter_context(patch.object(decision_geo, "combined", discover))
        stack.enter_context(patch.object(decision_clinic, "fetch", fetch_study))
        stack.enter_context(patch.object(decision_hub, "searchpapers", literature))
        # Historical full FDA/Orange Book tables were not frozen. Exercise the
        # product's ordinary missing-source path. Never import an old decision.
        stack.enter_context(patch.object(decision_industry, "_get", return_value=(None, None)))
        for module, code in ((national14, "JP"), (cn14, "CN")):
            record = next(f for f in self.question["national14"] if f["country"] == code)
            stack.enter_context(patch.object(module, "fetch", national_feed(record)))


class PortfolioHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = []
        self.links = []
        self.active = None
        self.article_text = {}
        self.article_urls = {}

    def handle_starttag(self, tag, attrs):
        info = dict(attrs)
        if tag == "article" and info.get("id", "").startswith("a"):
            self.active = info["id"][1:]
            self.cards.append(self.active)
            self.article_text[self.active] = []
            self.article_urls[self.active] = set()
        if self.active and tag == "a":
            self.article_urls[self.active].add(info.get("href"))
        if tag == "a" and re.fullmatch(r"#a[0-9a-f]{18}", info.get("href", "")):
            self.links.append(info["href"][2:])


    def handle_endtag(self, tag):
        if tag == "article":
            self.active = None

    def handle_data(self, value):
        if self.active:
            self.article_text[self.active].append(value)


def check_evidence(cards, html, cutoff):
    counts = Counter()
    for card in cards:
        key = card["key"]
        evidence = card["evidence"]
        require(evidence["asset"] == key and evidence["as_of"] == cutoff and
                card["policy"]["evidence_hash"] == digest(evidence), "Evidence and policy disagree")
        claims = {r["id"]:r for r in evidence["claims"]}
        require(len(claims) == len(evidence["claims"]), "Duplicate evidence identifiers")
        for gate in card["policy"]["evidence_gates"].values():
            require(all(cid in claims and claims[cid]["study"] == evidence["focus"] for cid in gate["claim_ids"]),
                    "Evidence gate references a missing claim or a different indication")
        text = " ".join(html.article_text[key])
        require(card["triage"]["change_if"] in text, "Dossier export dropped the reconsideration condition")
        for claim in claims.values():
            counts[claim["kind"] + "/" + claim["scope"]] += 1
            for source in claim.get("sources", [claim["source"]]):
                require(source["url"] in html.article_urls[key] and source["locator"] in text
                        and source["date"] <= cutoff, "Export dropped a dated source or locator")
    return dict(counts)


def browser(job):
    from playwright.sync_api import sync_playwright
    url = job["url"]
    out = Path(job["receipts"])
    mode = job["mode"]
    token = (Path(job["data"]) / "operator.token").read_text().strip()
    browser_path = job.get("browser")
    if not browser_path:
        cached = sorted((Path.home() / ".cache/ms-playwright").glob(
            "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
        browser_path = str(cached[-1]) if cached else None
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser_path, headless=True)
        page = app.new_page(viewport={"width": 1360, "height": 900}, accept_downloads=True)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(45000)
        page.goto(url + "/#atlas/ask", wait_until="domcontentloaded")
        page.get_by_label("Локальный ключ").fill(token)
        page.get_by_role("button", name="Открыть", exact=True).click()
        page.get_by_label("Ваш вопрос").fill(job["question"])
        page.locator('[name=speed][value="' + mode + '"]').check()
        with page.expect_response(lambda r: r.url.endswith("/science/ask/submit")) as submitted:
            page.locator("#qgo").click()
        run = submitted.value.json()["id"]
        page.locator("[data-dreport]:enabled").wait_for(timeout=150000)
        page.locator(".rs15").wait_for()
        ready = page.locator("#dstatus").inner_text()
        with page.expect_download(timeout=60000) as downloaded:
            page.locator("[data-dreport]").click()
        report = out / ("workflow-" + mode + ".html")
        downloaded.value.save_as(report)
        archive = None
        pricing = None
        if mode == "full":
            response = page.request.post(url + "/api/science/decisions/report", data={"id": run},
                                         headers={"Authorization": "Bearer " + token, "X-Radar-UI": "1"})
            require(response.ok, "Cannot read the finished report")
            report = response.json()
            result_version = report["status"]["version"]
            card = next(c for c in report["cards"] if c["modality"] == "molecule")
            page.locator("#dfind").fill(card["name"])
            page.locator('#drows [data-dkey="' + card["key"] + '"]').click()
            page.get_by_text(card["triage"]["change_if"], exact=False).first.wait_for()
            page.locator('#dcard [data-dtab="market"]').first.click()
            assumptions = dict(eligible=1000, access=.6, share=.2, launch=1, duration=6, packsPerMonth=1)
            for name, value in assumptions.items():
                page.locator('#decon [name="' + name + '"]').fill(str(value))
            samples = []
            for price in (40000, 30000):
                page.locator('#decon [name="price"]').fill(str(price))
                previous_form = page.locator("#decon").element_handle()
                with page.expect_response(lambda r: r.url.endswith("/science/decisions/whatif12")) as updated:
                    page.locator("#decon button").click()
                r = updated.value
                require(r.ok, "Price recalculation failed")
                row = next(s for s in r.json()["economics"]["scenarios"] if s["id"] == "BASE")
                samples.append(dict(inputs=r.request.post_data_json["inputs"]["BASE"], revenue=row["revenue"],
                                    packs=row["packs"], leader=r.json()["work"]["leader"],
                                    allowed=r.json()["work"]["allowed"]))
                previous_form.wait_for_element_state("hidden")
            diff = {k for k in samples[0]["inputs"] if samples[0]["inputs"][k] != samples[1]["inputs"].get(k)}
            require(diff == {"price"} and all(s["packs"] == 570 and not s["allowed"] for s in samples)
                    and [s["revenue"] for s in samples] == [22800000, 17100000],
                    "Unexpected result from the one-parameter scenario")
            pricing = dict(key=card["key"], name=card["name"], basis="explicit_demonstration",
                           original_card_sha256=digest(card), samples=samples)
            page.locator("#dcard [data-dclose]").click()
            # Jump to a known immutable, historical id through the same URL a
            # returning user opens. A fresh data root contains only this ledger.
            with page.expect_response(lambda r: r.url.endswith("/science/decisions/status")
                                      and r.request.post_data_json.get("id") == BASELINE) as archived:
                page.goto(url + "/#atlas/ask/" + BASELINE, wait_until="domcontentloaded")
            require(archived.value.json()["version"] != result_version, "Historical view lost its version")
            page.locator("[data-dreport]:enabled").wait_for(timeout=90000)
            archive = page.locator("#dstatus").inner_text()
            with page.expect_response(lambda r: r.url.endswith("/science/prism/card")
                                      and r.request.post_data_json.get("id") == BASELINE) as opened:
                page.locator("#drows [data-dkey]").first.click()
            reply = opened.value.json()
            require(opened.value.ok and not reply.get("card", {}).get("evidence"),
                    "Historic dossier request failed or supplied a replacement contract")
            page.locator("#dcard h2").wait_for()
            require("Архивная версия" in page.locator("#dcard").inner_text(),
                    "Historic dossier notice missing: " + page.locator("#dcard").inner_text()[:250])
            page.locator("#dcard [data-dclose]").click()
        require(not errors, "Browser JS errors: " + repr(errors))
        app.close()
    return dict(id=run, status_text=ready, archive_status_text=archive, page_errors=errors, scenario=pricing)


def archive_digests(folder):
    return {str(f.relative_to(folder)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in folder.rglob("*.json")}


def worker(job):
    # Configure the product before importing any module with data path globals.
    sys.path.insert(0, str(ROOT))
    data = Path(job["data"])
    data.mkdir(mode=0o700)
    snap = Snapshot(Path(job["archive"]))
    historical = data / "decisions-v5" / BASELINE
    historical.mkdir(parents=True)
    for f in snap.ledger.glob("*.json"):
        shutil.copyfile(f, historical / f.name)
    (data / "questions").mkdir()
    question_copy = data / "questions" / (BASELINE + ".json")
    shutil.copyfile(snap.question_path, question_copy)
    before = archive_digests(historical)
    build = build_fingerprint()
    misses = []
    attempts = []

    def local_network(event, args):
        if event == "socket.connect" and args[0].family in (socket.AF_INET, socket.AF_INET6):
            if args[1][0] not in ("127.0.0.1", "::1", "localhost"):
                attempts.append(str(args[1][0]))
                raise PermissionError("External network is disabled for this replay")

    sys.addaudithook(local_network)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener, ExitStack() as stack:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        job["url"] = "http://127.0.0.1:" + str(port)
        os.environ.update(RADAR_DATA=str(data), RADAR_FACTORY=str(data / "factory"),
                          RADAR_LOCAL_DIR=str(data / "disabled-model"), RADAR_AUTO_RUN="0", RADAR_PORT=str(port))
        import server, uvicorn
        from urllib.request import Request, urlopen
        snap.local_adapters(stack, misses)
        stack.enter_context(patch.object(server, "ts", side_effect=OSError("local replay")))
        service = uvicorn.Server(uvicorn.Config(server.app, log_level="warning", access_log=False))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 40
            while not service.started:
                require(thread.is_alive() and time.monotonic() < deadline, "Local service failed to start")
                time.sleep(.05)
            job["question"] = snap.question["question"]
            result = subprocess.run([job["browser_python"], "-B", str(SCRIPT), "--browser-worker"],
                                    input=json.dumps(job), text=True, capture_output=True, timeout=250)
            require(result.returncode == 0, "Browser check failed: " + result.stderr[-3500:])
            ui = json.loads(result.stdout)
            run = ui["id"]
            token = (data / "operator.token").read_text().strip()

            def api(op, run_id=run, **params):
                body = json.dumps(dict(id=run_id, **params)).encode()
                req = Request(job["url"] + "/api/science/" + op, data=body, headers={
                    "Authorization": "Bearer " + token, "Content-Type": "application/json", "X-Radar-UI": "1"})
                with urlopen(req, timeout=45) as response:
                    return json.load(response)

            answer = api("ask/read")
            result = api("decisions/report")
            ledger = result["status"]
            cards = result["cards"]
            keys = [c["key"] for c in cards]
            require(ledger["state"] == "done" and len(set(keys)) == ledger["done"] == ledger["total"]
                    and not ledger["failures"], "Release has missing, duplicated or failed cards")
            require(ledger["records"] == len(answer["items"]) and ledger["hash"] == digest(answer["items"]),
                    "Question and report inputs disagree")
            require(all(c["input_hash"] == ledger["hash"] for c in cards), "Card input mismatch")
            html = (Path(job["receipts"]) / ("workflow-" + job["mode"] + ".html")).read_bytes()
            parsed = PortfolioHTML()
            parsed.feed(html.decode())
            require(parsed.cards == keys and sorted(parsed.links) == sorted(keys), "Incomplete HTML export")
            clinical_claims = check_evidence(cards, parsed, answer["params"]["end"])
            telemetry = api("ask/relay")
            require(telemetry["state"] == "done" and telemetry["nodes"]["release"]["done"] >= len(keys),
                    "Missing completed release operations")
            archive = api("decisions/report", BASELINE)
            exported = api("decisions/export", BASELINE)
            historical_html = PortfolioHTML()
            historical_html.feed(exported["html"])
            require(historical_html.cards == [r["key"] for r in snap.status["rows"]] and
                    all("Архивная карточка" in " ".join(values) for values in historical_html.article_text.values()),
                    "Historical HTML lacks its original order or scope notice")
            require(archive["status"] == snap.status and archive_digests(historical) == before
                    and question_copy.read_bytes() == snap.question_path.read_bytes(),
                    "Opening the archive changed its stored status or dossiers")
            scenario = ui.pop("scenario") or {}
            if scenario:
                card = next(c for c in cards if c["key"] == scenario["key"])
                require(digest(api("decisions/card", key=card["key"])) == scenario["original_card_sha256"],
                        "Scenario overwrote the base dossier")
            followup = None
            if job["mode"] == "fast":
                baseline = next(c for c in cards if not c["gate"]["deep"])
                deeper = api("prism/deepen", key=baseline["key"])
                require(deeper["mode"] == "single" and deeper["card"]["followup_of"] == run and
                        deeper["card"]["key"] == baseline["key"] and deeper["card"]["input_hash"] == ledger["hash"] and
                        api("decisions/card", key=baseline["key"]) == baseline, "Deepening changed the FAST baseline")
                followup = dict(key=baseline["key"], name=baseline["name"], papers=deeper["card"]["papers"]["status"])
            require(build_fingerprint() == build, "The build changed during this replay")
            require(not attempts, "Unexpected external HTTP attempt")
            return dict(mode=job["mode"], id=run, version=ledger["version"], build_sha256=build, fixture=snap.manifest(),
                        source_window=answer["params"], hash=ledger["hash"], records=ledger["records"],
                        ncts=ledger["ncts"], done=ledger["done"], total=ledger["total"],
                        excluded_controls=len(ledger["excluded"]), buckets=ledger["counts"],
                        evidence_claims=clinical_claims, deep=ledger.get("deep"), audit_sample=ledger.get("audit"),
                        paper_states=dict(Counter(c["papers"]["status"] for c in cards)),
                        routes={c["key"]: c["triage"]["bucket"] for c in cards},
                        priorities={c["key"]: c.get("gate", {}).get("deep") for c in cards},
                        criteria_filled={k:sum(c["metrics"].get(k) is not None for c in cards)
                                         for k in sorted(cards[0]["metrics"])},
                        runtime_ms=telemetry["finished"] - telemetry["started"],
                        relay_modules=len(telemetry["nodes"]), html_cards=len(parsed.cards),
                        html_sha256=hashlib.sha256(html).hexdigest(),
                        historical_digest=digest(before), archive_cards=len(archive["cards"]),
                        literature_scope_misses=misses, external_attempts=attempts, browser=ui, scenario=scenario, single_followup=followup)
        finally:
            service.should_exit = True
            thread.join(30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-data", required=True, type=Path)
    parser.add_argument("--receipts", required=True, type=Path)
    parser.add_argument("--browser-python", required=True)
    parser.add_argument("--browser", help="Optional path to an installed Chromium executable")
    args = parser.parse_args()
    source = args.archive_data.resolve()
    out = args.receipts.resolve()
    require(not out.is_relative_to(source), "Receipts must be outside the read-only archive")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    comparisons = {}
    with tempfile.TemporaryDirectory(prefix="radar-workflow-") as tmp:
        code = Path(tmp) / "code"
        fingerprint = freeze_build(code)
        driver = code / SCRIPT.relative_to(ROOT)
        downloads = Path(tmp) / "reports"
        downloads.mkdir()
        for mode in ("full", "fast"):
            job = dict(mode=mode, data=str(Path(tmp) / mode), archive=str(source), receipts=str(downloads),
                       browser_python=args.browser_python, browser=args.browser)
            run = subprocess.run([sys.executable, "-B", str(driver), "--worker"], cwd=code,
                                 input=json.dumps(job), text=True, capture_output=True, timeout=320)
            require(run.returncode == 0, mode + ": " + run.stderr[-6500:])
            comparisons[mode] = json.loads(run.stdout)
        full, fast = comparisons["full"], comparisons["fast"]
        require(full["hash"] == fast["hash"] and full["fixture"] == fast["fixture"], "Paired inputs differ")
        require(full["build_sha256"] == fast["build_sha256"] == fingerprint, "Replayed build differs from capture")
        require(full["routes"].keys() == fast["routes"].keys(), "Candidate populations differ")
        changes = {k: [v, fast["routes"][k]] for k, v in full["routes"].items() if v != fast["routes"][k]}
        priority = {"review", "early", "license", "combo"}
        missed = [k for k, bucket in full["routes"].items() if bucket in priority and not fast["priorities"][k]]
        receipt = dict(status="pass", acquisition="Archived CT.gov selection, parsed trial cache and literature searches; "
                       "historical national feeds; complete FDA/Orange Book tables unavailable; local model disabled.",
                       same_normalized_inputs=True, modes=comparisons, bucket_changes=changes,
                       full_priority_deferred_by_fast=missed,
                       inference="Paired replay, independent cold caches. FULL is a comparison policy, not expert truth.")
        for mode in ("full", "fast"):
            filename = "workflow-" + mode + ".html"
            # Rename only finished downloads from the same paired, validated build.
            publish_file(downloads / filename, out / filename)
        write(downloads / "workflow.json", receipt)
        publish_file(downloads / "workflow.json", out / "workflow.json")
    print(json.dumps({m: {k: d[k] for k in ("records", "done", "deep", "audit_sample", "runtime_ms", "buckets")}
                      for m, d in comparisons.items()}, ensure_ascii=False))


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["--browser-worker"]:
        print(json.dumps(browser(json.load(sys.stdin)), ensure_ascii=False))
    elif sys.argv[1:] == ["--worker"]:
        print(json.dumps(worker(json.load(sys.stdin)), ensure_ascii=False))
    else:
        main()
