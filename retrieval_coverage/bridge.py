"""Additive opt-in boundary for v5.6; never promotes discovery into clinical proof."""
from copy import deepcopy

from .models import SCHEMA
from .identity import normalize

SCHEMA_BRIDGE = "retrieval-evidence-candidates/1"


def _country_observations(row):
    observations = []
    for item in row.get("provenance", []) or [row]:
        metadata = item.get("metadata", {})
        geography = metadata.get("geography", {})
        role = metadata.get("country_role")
        if not role and isinstance(geography, dict):
            role = geography.get("country_role") or geography.get("role")
        observations.append(dict(source=item.get("source"), source_id=item.get("source_id"),
                                 countries=item.get("countries", []), country_role=role or "unspecified",
                                 geography=geography))
    return observations


def _country_role(row):
    roles = {item["country_role"] for item in _country_observations(row)}
    return next(iter(roles)) if len(roles) == 1 else "source_dependent"


def evidence_candidates(report):
    # Carry screening receipts by document identity. Do not reorder records:
    # primary-publication reading has its own priority and stable tie-breaks.
    rankings = {}
    for item in report.get("ranking") or []:
        if isinstance(item, dict) and isinstance(item.get("retrieval_id"), str):
            rankings.setdefault(item["retrieval_id"], []).append(item)
    result = []
    for row in report.get("records", []):
        observed = rankings.get(row["retrieval_id"], [])
        result.append(dict(
            candidate_id=row["retrieval_id"], record_type=row["kind"],
            title=row["title"], identifiers=row.get("identifiers", {}),
            source_urls=sorted({p["url"] for p in row.get("provenance", []) if p.get("url")}),
            provenance=row.get("provenance", []), dates=row.get("dates", {}),
            country_role=_country_role(row), country_observations=_country_observations(row),
            countries=row.get("countries", []), phases=row.get("phases", []),
            relations=row.get("links", []), abstract=row.get("abstract", ""),
            admission_state="requires_source_and_scope_review",
            clinical_claims=[], effect_estimates=[], regulatory_decision_verified=False,
            identity_key=row.get("identity_key"), identity_aliases=row.get("identity_aliases", []),
            identifier_conflicts=row.get("identifier_conflicts", []),
            date_observations=row.get("date_observations", []),
            metadata_conflicts=row.get("metadata_conflicts", []),
            negative_notice_observations=row.get("metadata", {}).get("negative_notice_observations", {}),
            ranking=deepcopy(observed[0]) if len(observed) == 1 else None,
            ranking_status="available" if len(observed) == 1 else "ambiguous" if observed else "unavailable",
            ranking_observations=deepcopy(observed) if len(observed) > 1 else [],
        ))
    return dict(schema=SCHEMA_BRIDGE, retrieval_schema=report.get("schema"),
                query=report.get("query"), retrieval_status=report.get("status"),
                candidates=result, coverage=report.get("coverage", []),
                ranking_provenance=dict(manifest=deepcopy(report.get("manifest")),
                                        as_of=report.get("updated_at"),
                                        record_order="report_records_unchanged",
                                        interpretation="Screening order only; not relevance adjudication or evidence strength"),
                integration_rules=[
                    "Attach candidates to candidate_deepening through explicit identifiers after scope review.",
                    "Do not replace an outcome table with a publication mention or regulator hyperlink.",
                    "Keep trial, document, product and event identity separate.",
                    "Do not assign clinical benefit, safety, registration or commercial scores from retrieval rank.",
                    "Use raw snapshot hash and source dates when creating evidence_chain observations.",
                ])


def inventory_extension(report, existing=None):
    value = dict(existing or {})
    value["retrieval_coverage"] = deepcopy(dict(
        schema=SCHEMA, as_of=report.get("updated_at"),
        query=report.get("query"), sources=report.get("sources", []),
        streams=report.get("coverage", []), status=report.get("status"),
        unique_records=report.get("counts", {}).get("unique_records"),
        counts=report.get("counts"), followups=report.get("followups"),
        enrichment=report.get("enrichment"), transport=report.get("transport"),
        transport_scope=report.get("transport_scope"), limits=report.get("limits"),
        world_recall=None))
    return value


def known_item_recall(report, expected):
    """Only known item recall, not database/global recall. expected is [{namespace,id}]."""
    observed = {(ns.lower(), normalize(ns, value)) for record in report.get("records", [])
                for ns, vals in record.get("identifiers", {}).items() for value in vals}
    checks = [dict(item, found=(item["namespace"].lower(), normalize(item["namespace"], item["id"])) in observed)
              for item in expected]
    found = sum(row["found"] for row in checks)
    return dict(found=found, expected=len(expected), recall=found / len(expected) if expected else None,
                scope="Predeclared known items only; not global sensitivity", items=checks)
