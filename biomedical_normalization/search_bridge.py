"""Opt-in replacement for name-only candidate grouping; every occurrence is retained."""
from copy import deepcopy

from .contract import digest, HARD_FIELDS
from .contexts import normalize_therapy_line


def identify_items(items, service, *, as_of=None, query=None, outside=None):
    if not isinstance(items, list):
        raise ValueError("items must be an array")
    groups, mentions, skipped, links = {}, [], [], []
    total_occurrences = 0
    for index, event in enumerate(items):
        if not isinstance(event, dict):
            skipped.append(dict(index=index, raw=deepcopy(event), reason="malformed_event"))
            continue
        if query is not None and outside is not None:
            reason = outside(event, query)
            if reason:
                skipped.append(dict(index=index, raw=deepcopy(event), reason=reason))
                continue
        values = event.get("interventions") or event.get("product_names") or [event.get("name", "")]
        if not isinstance(values, list):
            values = [values]
        for position, raw in enumerate(values):
            total_occurrences += 1
            try:
                value = raw if isinstance(raw, dict) else dict(text=str(raw))
                text = value.get("text", value.get("name", ""))
                kind = value.get("entity_kind") or event.get("entity_kind") or (
                    "product" if event.get("kind") == "cell" else "molecule" if event.get("kind") == "molecule" else "product")
                attr = deepcopy(event.get("identity_attributes") or {})
                extra = value.get("attributes") or {}
                if not isinstance(attr, dict) or not isinstance(extra, dict):
                    raise ValueError("identity attributes must be objects")
                attr.update(extra)
                for field in HARD_FIELDS:
                    if field in event and field not in attr:
                        attr[field] = deepcopy(event[field])
                request = dict(text=text, kind=kind, attributes=attr,
                               identifiers=deepcopy(value.get("identifiers") or event.get("identifiers") or []))
                result = service.resolve(request, as_of=as_of)
            except (TypeError, ValueError, KeyError) as error:
                skipped.append(dict(index=index, intervention_index=position, raw=deepcopy(raw),
                    source_event=deepcopy(event), reason="invalid_mention", error=str(error)))
                continue
            locator = dict(index=index, intervention_index=position, event_id=event.get("event_id"),
                           source_record_id=event.get("source_record_id"), nct=event.get("nct"),
                           source_version=event.get("source_version"), url=event.get("url"),
                           source_snapshot_sha256=event.get("source_snapshot_sha256"))
            mention_id = "mention:" + digest([locator, raw])
            scope = {field: deepcopy(attr.get(field)) for field in HARD_FIELDS}
            if scope.get("therapy_line") is not None:
                line = normalize_therapy_line(scope["therapy_line"])
                if line["status"] == "normalized":
                    scope["therapy_line"] = line["value"]
            # Unresolved identical labels across trials remain independent hypotheses.
            key = digest([result["canonical_id"] or mention_id, scope])[:18]
            label = service.entities[result["canonical_id"]]["label"] if result["canonical_id"] else text
            group = groups.setdefault(key, dict(key=key, name=label, kind=event.get("kind", "unknown"),
                entity_kind=kind, aliases=[], indices=[], mention_ids=[], canonical_id=result["canonical_id"],
                identity_status=result["status"], identity_context=scope,
                normalization_manifest=service.manifest(as_of), effect_transfer_allowed=False))
            if text not in group["aliases"]:
                group["aliases"].append(text)
            if index not in group["indices"]:
                group["indices"].append(index)
            group["mention_ids"].append(mention_id)
            mentions.append(dict(id=mention_id, raw=deepcopy(raw), event_locator=locator, resolution=result))
            links.append([index, text, key])
    return dict(raw=deepcopy(items), groups=list(groups.values()), mentions=mentions, skipped=skipped, links=links,
                input_events=len(items), input_occurrences=total_occurrences, retained_mentions=len(mentions),
                rejected_occurrences=sum(s.get("reason") == "invalid_mention" for s in skipped),
                all_input_events_accounted_for=all(
                    any(i == m["event_locator"]["index"] for m in mentions) or any(i == s["index"] for s in skipped)
                    for i in range(len(items))), manifest=service.manifest(as_of))
