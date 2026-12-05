"""Resumable, independently auditable retrieval; no production orchestrator imports."""
from collections import Counter, defaultdict
from dataclasses import fields, replace
from pathlib import Path
import fcntl
import hashlib
import inspect
import json
import time
import re

from .identity import deduplicate, extract_identifiers, TRIAL_NAMESPACES
from .models import Query, Record, Page, SourceError, SCHEMA, VERSION, digest, utcnow
from .planner import plan, split_date_query
from .ranking import rank
from .transport import atomic_json

_RECORD_FIELDS = {f.name for f in fields(Record)}


class Retriever:
    def __init__(self, adapters, output_dir, *, transport=None):
        self.adapters = dict(adapters)
        self.root = Path(output_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "pages").mkdir(exist_ok=True)
        self.transport = transport
        self.state_path = self.root / "checkpoint.json"
        self.cancelled = None
        self.progress = None
        self._callback_error = None

    def _control_call(self, callback, *args):
        """Keep scheduler pause/cancel signals distinct from adapter failures.

        The caller owns the signal type. No scheduler imports are needed here;
        a callback exception must leave through the same invocation unchanged.
        """
        try:
            return callback(*args)
        except Exception as error:
            self._callback_error = error
            raise

    def _manifest(self):
        manifest = {}
        for name, adapter in self.adapters.items():
            filename = inspect.getsourcefile(type(adapter))
            manifest[name] = dict(version=getattr(adapter, "version", "unversioned"),
                                  source_sha256=hashlib.sha256(Path(filename).read_bytes()).hexdigest() if filename else None)
        for name in ("engine", "models", "identity", "planner", "transport", "ranking"):
            p = Path(__file__).with_name(name + ".py")
            manifest["core:" + name] = hashlib.sha256(p.read_bytes()).hexdigest()
        return manifest

    def _save(self):
        self.state["updated_at"] = utcnow()
        atomic_json(self.state_path, self.state)
        if self.progress:
            self._control_call(self.progress, dict(stage="retrieval", event="checkpoint", checkpoint=str(self.state_path),
                               pages=sum(len(v["pages"]) for v in self.state["lanes"].values()),
                               lanes=len(self.state["lanes"]), cancelled=bool(self.state.get("cancelled"))))

    def _cancelled(self):
        if self.state.get("cancelled"):
            return True
        if self.cancelled and self._control_call(self.cancelled):
            self.state["cancelled"] = True
            self._save()
            return True
        return False

    def _add_lane(self, source, query, stage, *, mode="search", seed=None, parent=None):
        payload = dict(source=source, query=query.to_dict(), stage=stage, mode=mode, seed=seed, parent=parent)
        seed_key = [seed.get("source"), seed.get("source_id"), seed.get("source_version")] if seed else None
        key = digest([source, query.to_dict(), stage, mode, seed_key])[:24]
        if key not in self.state["lanes"]:
            self.state["lanes"][key] = dict(payload, id=key, cursor=None, pages=[], totals=[],
                                            status="pending", warnings=[], errors=[], seen_cursors=[])
        return self.state["lanes"][key]

    def _rows(self):
        records = []
        for lane in self.state["lanes"].values():
            for page in lane["pages"]:
                path = self.root / page["path"]
                body = path.read_bytes()
                if hashlib.sha256(body).hexdigest() != page["sha256"]:
                    raise SourceError("Stored page checksum mismatch", category="checkpoint_corrupt")
                records.extend(json.loads(body)["records"])
        return records

    def _process(self, lane, max_pages, deadline):
        if lane["status"] in {"complete", "provider_window", "cursor_loop", "partitioned", "inconsistent_total", "pagination_overlap", "provider_changed", "empty_page_with_cursor"}:
            return
        if self._cancelled():
            return
        adapter = self.adapters[lane["source"]]
        query = Query(**lane["query"])
        lane["errors"] = lane.get("errors", [])
        for _ in range(max_pages):
            if self._cancelled():
                return
            if time.monotonic() >= deadline:
                lane["status"] = "time_budget"
                self._save()
                return
            cursor = lane["cursor"]
            start_receipts = len(self.transport.receipts) if self.transport else 0
            started = time.monotonic()
            try:
                if lane["mode"] == "search":
                    page = adapter.search(query, cursor=cursor)
                elif lane["mode"] in {"references", "citations"}:
                    seed = Record(**{k: v for k, v in lane["seed"].items() if k in _RECORD_FIELDS})
                    page_number = cursor.get("page", 1) if isinstance(cursor, dict) else cursor or 1
                    page = adapter.references(seed, page=page_number, page_size=query.page_size, direction=lane["mode"])
                elif lane["mode"] == "fulltext":
                    seed = Record(**{k: v for k, v in lane["seed"].items() if k in _RECORD_FIELDS})
                    row = adapter.fulltext(seed)
                    page = Page([row], total=1, exhausted=True)
                else:
                    raise ValueError("Unknown lane mode")
                if not isinstance(page, Page):
                    raise TypeError("Adapter must return Page")
                # Validate again: an adapter may have mutated a dataclass after construction.
                page.__post_init__()
                if lane["mode"] in {"references", "citations"}:
                    page.warnings.append("Related-document traversal is not filtered by original clinical geography/phase/date window; review source dates.")
                fetched = utcnow()
                receipts = self.transport.receipts[start_receipts:] if self.transport else []
                snapshots = [{k: r[k] for k in ("source", "url", "sha256", "fetched_at", "status") if k in r}
                             for r in receipts if r.get("sha256")]
                good = []
                for record in page.records:
                    if not record.source_id or not record.source or not record.title or not record.kind:
                        page.excluded += 1
                        page.exclusion_reasons["missing_identity_or_title"] = page.exclusion_reasons.get("missing_identity_or_title", 0) + 1
                        continue
                    record.retrieved_at = record.retrieved_at or fetched
                    record.source_version = record.source_version or page.source_version or getattr(adapter, "version", "")
                    record.metadata = dict(record.metadata, retrieval=dict(stage=lane["stage"], mode=lane["mode"],
                                          query_sha256=digest(lane["query"]), snapshots=snapshots))
                    good.append(record)
                page.records = good
                page.__post_init__()
                value = dict(schema=SCHEMA, lane_id=lane["id"], query=lane["query"], stage=lane["stage"],
                             requested_cursor=cursor, captured_at=fetched, adapter=self.state["manifest"][lane["source"]],
                             **page.to_dict())
                content_id = digest(value)
                path = self.root / "pages" / (content_id + ".json")
                atomic_json(path, value)
                meta = dict(path=str(path.relative_to(self.root)),
                            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                            raw_count=page.raw_count, parsed=len(page.records), excluded=page.excluded,
                            record_keys=[digest([r.source, r.source_id]) for r in page.records],
                            exclusion_reasons=page.exclusion_reasons, total=page.total,
                            source_version=page.source_version, captured_at=fetched,
                            elapsed_s=round(time.monotonic() - started, 6))
                old_keys = {k for p in lane["pages"] for k in p.get("record_keys", [])}
                new_keys = meta["record_keys"]
                overlap = len(new_keys) - len(set(new_keys) - old_keys)
                lane["duplicate_hits"] = lane.get("duplicate_hits", 0) + overlap
                lane["pages"].append(meta)
                if page.total is not None:
                    lane["totals"].append(page.total)
                    if len(set(lane["totals"])) > 1:
                        lane["warnings"].append("provider_total_changed_during_pagination")
                lane["warnings"] = sorted(set(lane["warnings"] + page.warnings))
                cursor_digest = digest(cursor)
                lane["seen_cursors"].append(cursor_digest)
                lane["cursor"] = page.next_cursor
                raw = sum(p["raw_count"] for p in lane["pages"])
                if overlap:
                    lane["status"] = "pagination_overlap"
                    lane["warnings"].append("overlapping_source_record_ids_across_pages")
                elif len(set(lane["totals"])) > 1:
                    lane["status"] = "provider_changed"
                elif page.exhausted:
                    if page.total is not None and raw < page.total and lane["mode"] == "search":
                        lane["status"] = "inconsistent_total"
                        lane["warnings"].append("exhausted_before_reported_total")
                    else:
                        lane["status"] = "complete"
                elif page.next_cursor is None:
                    lane["status"] = "provider_window"
                elif digest(page.next_cursor) in lane["seen_cursors"]:
                    lane["status"] = "cursor_loop"
                    lane["warnings"].append("provider_repeated_cursor")
                elif page.raw_count == 0:
                    lane["status"] = "empty_page_with_cursor"
                    lane["warnings"].append("provider_empty_nonterminal_page")
                else:
                    lane["status"] = "page_budget"
                self._save()
                if lane["status"] != "page_budget":
                    return
            except SourceError as e:
                if e is self._callback_error:
                    raise
                if e.category == "cancelled":
                    self.state["cancelled"] = True
                lane["status"] = "partial_error" if lane["pages"] else "unavailable"
                lane["errors"].append(dict(at=utcnow(), cursor=cursor, **e.to_dict()))
                self._save()
                return
            except Exception as e:
                if e is self._callback_error:
                    raise
                lane["status"] = "partial_error" if lane["pages"] else "adapter_error"
                lane["errors"].append(dict(at=utcnow(), cursor=cursor, category="adapter_error",
                                           message=type(e).__name__ + ": " + str(e)))
                self._save()
                return

    def _followups(self, query, records, limit):
        candidates = {}
        for row in records:
            values = []
            if row["kind"] == "trial":
                values.extend(v for ns, ids in row.get("identifiers", {}).items() if ns.lower() in TRIAL_NAMESPACES for v in ids)
            for link in row.get("links", []):
                for key in ("identifier", "pmid", "pmcid", "doi", "target_id", "id"):
                    val = link.get(key)
                    if isinstance(val, str) and val.strip():
                        values.append(val)
            registry = row.get("metadata", {}).get("registry_identifiers", {})
            if isinstance(registry, dict):
                values.extend(v for ids in registry.values() for v in (ids if isinstance(ids, list) else [ids]))
            for value in values:
                if not isinstance(value, str) or not value.strip() or len(value) > 200:
                    continue
                candidates.setdefault(value, []).append(row["source"] + ":" + row["source_id"])
        ordered = sorted(candidates)
        scheduled = {identifier for lane in self.state["lanes"].values() if lane["stage"] == "linked_identifier" for identifier in lane["query"]["identifiers"]}
        selected = [value for value in ordered if value not in scheduled][:limit]
        for identifier in selected:
            # Related documents can be outside the original recruitment geography;
            # retain the relationship and do not claim them as eligible trials.
            follow = replace(query, text="", identifiers=[identifier], countries=[], phases=[], since=None,
                             options=dict(query.options, related_document_search=True))
            if identifier.isdigit() or re.fullmatch(r"PMC\d+", identifier, re.I):
                targets = {"pubmed", "europe_pmc"}
            elif re.match(r"(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/", identifier, re.I):
                targets = {"pubmed", "europe_pmc", "crossref", "openalex"}
            elif re.fullmatch(r"(?:https://openalex.org/)?W\d+", identifier):
                targets = {"openalex"}
            else:
                targets = {"pubmed", "europe_pmc", "ctgov"}
            for source in self.adapters:
                if source in targets:
                    scoped = replace(follow, date_field="published") if source != "ctgov" and query.until else follow
                    self._add_lane(source, scoped, "linked_identifier", parent=candidates[identifier][0])
        scheduled.update(selected)
        return dict(available_identifiers=len(ordered), scheduled_identifiers=len(set(ordered) & scheduled),
                    added_this_invocation=len(selected), remaining_identifiers=len(set(ordered) - scheduled),
                    selection="Next unscheduled identifiers in stable order; retrieval relationship only")

    def _report(self, query):
        rows = self._rows()
        records = deduplicate(rows)
        coverage = []
        sources = {}
        for source in self.adapters:
            own = [r for r in rows if r["source"] == source]
            sources[source] = dict(source=source, unique_records=len({r["source_id"] for r in own}),
                                   observed_record_versions=len({digest(r) for r in own}), lanes=0,
                                   raw_processed=0, excluded=0, pages=0, remaining_known_query_hits=0,
                                   unknown_total_lanes=0, complete_lanes=0, states={})
        for lane in self.state["lanes"].values():
            pages = lane["pages"]
            raw = sum(p["raw_count"] for p in pages)
            parsed = sum(p["parsed"] for p in pages)
            excluded = sum(p["excluded"] for p in pages)
            total = lane["totals"][-1] if lane["totals"] else None
            unique_parsed = len({k for p in pages for k in p.get("record_keys", [])})
            processed_distinct_lower_bound = unique_parsed + excluded
            remaining = max(total - processed_distinct_lower_bound, 0) if total is not None else None
            if len(set(lane["totals"])) > 1:
                remaining = None
            if lane["status"] == "partitioned":
                remaining = None
            reasons = Counter()
            for p in pages:
                reasons.update(p["exclusion_reasons"])
            row = dict(id=lane["id"], source=lane["source"], stage=lane["stage"], mode=lane["mode"],
                       query=lane["query"], parent=lane["parent"], status=lane["status"],
                       found=total, observed_totals=sorted(set(lane["totals"])), processed=raw,
                       parsed=parsed, unique_parsed=unique_parsed, duplicate_hits=lane.get("duplicate_hits", 0),
                       excluded=excluded, exclusion_reasons=dict(reasons),
                       remaining=remaining, pages=len(pages), next_cursor=lane["cursor"],
                       warnings=lane["warnings"], errors=lane["errors"],
                       complete=lane["status"] == "complete", denominator="Provider query hits; overlapping lanes are not additive")
            coverage.append(row)
            dest = sources[lane["source"]]
            dest["lanes"] += 1
            dest["raw_processed"] += raw
            dest["excluded"] += excluded
            dest["pages"] += len(pages)
            dest["remaining_known_query_hits"] += remaining or 0
            dest["unknown_total_lanes"] += remaining is None
            dest["complete_lanes"] += lane["status"] == "complete"
            dest["states"][lane["status"]] = dest["states"].get(lane["status"], 0) + 1
        by_id = {r["id"]: r for r in coverage}
        def complete_partition(row):
            if row["status"] != "partitioned":
                return row["complete"]
            children = [r for r in coverage if r["parent"] == row["id"] and r["stage"] == "date_partition"]
            row["complete"] = len(children) == 2 and all(complete_partition(r) for r in children)
            row["denominator"] = "Partition parent diagnostic; do not add to disjoint children"
            return row["complete"]
        for row in coverage:
            complete_partition(row)
        status = "complete_for_scheduled_queries" if coverage and all(r["complete"] for r in coverage) else "partial"
        unprocessed = self.state.get("followups", {}).get("remaining_identifiers", 0)
        if unprocessed or self.state.get("enrichment", {}).get("remaining_citation_seeds", 0) or self.state.get("enrichment", {}).get("remaining_open_fulltext_seeds", 0):
            status = "partial"
        if self.state.get("cancelled"):
            status = "cancelled"
        report = dict(schema=SCHEMA, version=VERSION, created_at=self.state["created_at"], updated_at=utcnow(),
                      status=status, query=query.to_dict(), query_plan=self.state["plan"], manifest=self.state["manifest"],
                      counts=dict(records_observed=len(rows), unique_records=len(records),
                                  duplicates_collapsed=len(rows) - len(records),
                                  kinds=dict(Counter(r["kind"] for r in records))),
                      records=records, ranking=rank(records, query), coverage=coverage, sources=list(sources.values()),
                      followups=self.state.get("followups", {}), enrichment=self.state.get("enrichment", {}),
                      transport={k: v - self._transport_before.get(k, 0) for k, v in self.transport.metrics().items()} if self.transport else {},
                      transport_scope="This invocation; coverage/pages include saved earlier invocations",
                      limits=["No world database recall is inferred from provider query totals.",
                              "Records are candidates for screening; retrieval is not clinical evidence validation.",
                              "Current registry versions are not reconstructed historical snapshots.",
                              "Country of recruitment, registry jurisdiction and publication affiliation differ.",
                              "Records, versions, trials, publications and regulator actions use different units.",
                              "Page and time budgets are explicit; rerun the identical output directory to resume."],
                      checkpoint=str(self.state_path))
        atomic_json(self.root / "report.json", report)
        return report

    def run(self, query, *, max_pages_per_lane=3, expand=False, followup_limit=0,
            citation_limit=0, fulltext_limit=0, seconds=300, partition_limit=0,
            cancelled=None, progress=None):
        if not isinstance(query, Query):
            query = Query(**query)
        if max_pages_per_lane < 1 or seconds <= 0 or min(followup_limit, citation_limit, fulltext_limit, partition_limit) < 0:
            raise ValueError("Budgets must be explicit, finite and nonnegative; pages/seconds positive")
        self.cancelled, self.progress = cancelled, progress
        self._callback_error = None
        if cancelled is not None and not callable(cancelled) or progress is not None and not callable(progress):
            raise TypeError("Cancellation and progress hooks must be callable")
        config = dict(query=query.to_dict(), expand=bool(expand), sources=sorted(self.adapters))
        manifest = self._manifest()
        self._transport_before = self.transport.metrics() if self.transport else {}
        lockfile = (self.root / ".retrieval.lock").open("a")
        try:
            try:
                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SourceError("This output directory is already being advanced", category="run_locked")
            if self.state_path.exists():
                self.state = json.loads(self.state_path.read_text())
                if self.state["config"] != config or self.state["manifest"] != manifest:
                    raise ValueError("Query/source/code changed. Use a new output directory to preserve the frozen run.")
            else:
                self.state = dict(schema=SCHEMA, config=config, manifest=manifest, created_at=utcnow(),
                                  updated_at=utcnow(), lanes={}, followups={}, enrichment={})
                for item in plan(query, expand=expand):
                    for source in self.adapters:
                        self._add_lane(source, Query(**item["query"]), item["stage"])
                self.state["plan"] = plan(query, expand=expand)
                self._save()
            # Explicit new invocation resumes the same saved cursor, never discards pages.
            self.state.pop("cancelled", None)
            deadline = time.monotonic() + seconds
            initial = list(self.state["lanes"].values())
            for lane in initial:
                self._process(lane, max_pages_per_lane, deadline)
            # NCBI documents ESearch's 10k window. Date partitioning is explicit and
            # disjoint, never silently switches modification to publication dates.
            partitions = 0
            for lane in list(self.state["lanes"].values()):
                if partitions >= partition_limit:
                    break
                if lane["source"] == "pubmed" and max(lane["totals"], default=0) > 10000 and lane["status"] != "partitioned":
                    children = split_date_query(Query(**lane["query"]))
                    if children:
                        lane["status"] = "partitioned"
                        for child in children:
                            new = self._add_lane("pubmed", child, "date_partition", parent=lane["id"])
                            self._process(new, max_pages_per_lane, deadline)
                        partitions += 1
            records = deduplicate(self._rows())
            if followup_limit and not self._cancelled():
                self.state["followups"] = self._followups(query, records, followup_limit)
            elif not self.state["followups"]:
                self.state["followups"] = dict(available_identifiers=None, scheduled_identifiers=0, remaining_identifiers=None, status="not_requested")
            before = {l["id"] for l in initial}
            for lane in list(self.state["lanes"].values()):
                if lane["stage"] == "linked_identifier" and lane["id"] not in before:
                    self._process(lane, max_pages_per_lane, deadline)
            eligible = [r for r in self._rows() if r["source"] == "europe_pmc" and r["kind"] in {"publication", "preprint", "fulltext"}]
            seeds = list({r["source_id"]: r for r in eligible}.values())
            seeds.sort(key=lambda r: r["source_id"])
            epmc = self.adapters.get("europe_pmc")
            citation_done = {l["seed"]["source_id"] for l in self.state["lanes"].values() if l["stage"] == "citation_chaining"}
            fulltext_done = {l["seed"]["source_id"] for l in self.state["lanes"].values() if l["stage"] == "open_fulltext"}
            citation_new = [seed for seed in seeds if seed["source_id"] not in citation_done][:citation_limit]
            if epmc and hasattr(epmc, "references") and not self._cancelled():
                for seed in citation_new:
                    for direction in ("references", "citations"):
                        lane = self._add_lane("europe_pmc", query, "citation_chaining", mode=direction, seed=seed, parent=seed["source_id"])
                        if lane["id"] not in before:
                            self._process(lane, max_pages_per_lane, deadline)
            oa = [r for r in seeds if r.get("metadata", {}).get("is_open_access") or r.get("metadata", {}).get("isOpenAccess") == "Y"]
            if epmc and hasattr(epmc, "fulltext") and not self._cancelled():
                for seed in [s for s in oa if s["source_id"] not in fulltext_done][:fulltext_limit]:
                    lane = self._add_lane("europe_pmc", query, "open_fulltext", mode="fulltext", seed=seed, parent=seed["source_id"])
                    if lane["id"] not in before:
                        self._process(lane, 1, deadline)
            citation_done = {l["seed"]["source_id"] for l in self.state["lanes"].values() if l["stage"] == "citation_chaining"}
            fulltext_done = {l["seed"]["source_id"] for l in self.state["lanes"].values() if l["stage"] == "open_fulltext"}
            self.state["enrichment"] = dict(citation_seeds_available=len(seeds), citation_seeds_scheduled=len(citation_done),
                                            open_fulltext_seeds_available=len(oa), open_fulltext_seeds_scheduled=len(fulltext_done),
                                            remaining_citation_seeds=len({s["source_id"] for s in seeds} - citation_done) if citation_limit else 0,
                                            remaining_open_fulltext_seeds=len({s["source_id"] for s in oa} - fulltext_done) if fulltext_limit else 0,
                                            requested=dict(citation_limit=citation_limit, fulltext_limit=fulltext_limit, followup_limit=followup_limit))
            self._save()
            return self._report(query)
        finally:
            fcntl.flock(lockfile, fcntl.LOCK_UN)
            lockfile.close()
