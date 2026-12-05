"""Lossless bridges for raw CT.gov, structured records and admitted dossier evidence.

Adapters operate on caller-supplied snapshots. They neither read live databases nor
fetch providers. Raw payloads and occurrence locators remain available in the bundle.
"""
from collections import Counter, defaultdict
from copy import deepcopy
import re

from .contract import VERSION, KINDS, digest, empty_context, lexical_key, mention_record, validate_bundle
from .contexts import bind_context, normalize_therapy_line
from .quantities import (
    normalize_quantity, normalize_dose, normalize_effect, normalize_date,
    normalize_money, normalize_population, normalize_identifier,
)
from .service import NormalizationService


def _source(source, payload):
    if not isinstance(source, dict) or not source.get("id"):
        raise ValueError("An explicit source id is required")
    result = deepcopy(source)
    result.setdefault("version", "canonical-json-sha256:" + digest(payload))
    result.setdefault("url", "")
    result.setdefault("available_at", None)
    result.setdefault("license", "unverified")
    result.setdefault("status", "unverified")
    result["normalization_input_sha256"] = digest(payload)
    # This hash is a canonical JSON projection hash, not a claim about original HTTP bytes.
    return result


class _Bundle:
    def __init__(self, raw, source, service=None, as_of=None):
        self.as_of = as_of
        self.service = service or NormalizationService(dict(schema_version=VERSION, entities=[], sources=[], relations=[]))
        self.data = deepcopy(self.service.catalog)
        self.data.update(mentions=[], contexts=[], claims=[], raw=deepcopy(raw), diagnostics=[])
        self.source = _source(source, raw)
        existing = {s["id"]: s for s in self.data["sources"]}
        if self.source["id"] in existing:
            if existing[self.source["id"]] != self.source:
                raise ValueError("Source id collision; use a distinct snapshot/source version id")
        else:
            self.data["sources"].append(self.source)
        self.entities = {e["id"]: e for e in self.data["entities"]}
        self.source_entity = self.add("source", self.source["id"], "/@source",
            attributes=dict(url=self.source["url"], version=self.source["version"], identity_eligible=False))
        self.date_entity = None
        if self.source.get("available_at"):
            self.date_entity = self.add("date", self.source["available_at"], "/@source/available_at",
                attributes=dict(normalized=normalize_date(self.source["available_at"]), identity_eligible=False))

    def add(self, kind, label, locator, *, attributes=None, identifiers=None):
        eid = "observed:" + kind + ":" + digest([
            self.source["id"], self.source["version"], self.source["normalization_input_sha256"], locator
        ])
        if eid in self.entities:
            return eid
        entity = dict(id=eid, kind=kind, label=str(label or "[unlabelled source occurrence]"),
            aliases=[], identifiers=identifiers or [], attributes=dict(attributes or {}, source_instance=True),
            source_ids=[self.source["id"]])
        self.data["entities"].append(entity)
        self.entities[eid] = entity
        return eid

    def mention(self, text, kind, locator, *, raw=None, attributes=None):
        m = mention_record(text, kind, self.source["id"], self.source["version"], locator,
                           raw=raw, attributes=attributes)
        query = dict(text=text, kind=kind, attributes=attributes or {})
        m["resolution"] = self.service.resolve(query, as_of=self.as_of or self.source.get("available_at"))
        self.data["mentions"].append(m)
        return m

    def context(self, locator):
        context = empty_context("context:" + digest([
            self.source["id"], self.source["version"], self.source["normalization_input_sha256"], locator
        ]), source_ids=[self.source["id"]])
        self.set(context, "source", [self.source_entity])
        if self.date_entity:
            self.set(context, "date", [self.date_entity])
        self.data["contexts"].append(context)
        return context

    def set(self, context, kind, ids, *, status="known"):
        context["slots"][kind] = dict(status=status, entity_ids=list(dict.fromkeys(ids)), source_ids=[self.source["id"]])

    def claim(self, raw, normalized, context, locator, kind):
        row = dict(id="claim:" + digest([self.source["id"], self.source["version"], locator, raw]),
                   kind=kind, context_id=context["id"], source_id=self.source["id"], locator=locator,
                   raw=deepcopy(raw), normalized=normalized, admission_ready=False)
        self.data["claims"].append(row)
        return row

    def finish(self):
        self.data["manifest"] = dict(self.service.manifest(self.as_of or self.source.get("available_at")), adapter_version=VERSION,
            input_canonical_sha256=digest(self.data["raw"]), raw_retained=True,
            raw_representation="parsed_JSON_values; original byte formatting not reconstructed",
            input_mentions=len(self.data["mentions"]), output_mentions=len(self.data["mentions"]))
        check = validate_bundle(self.data)
        if not check["valid"]:
            raise ValueError("Adapter produced invalid bundle: " + ";".join(check["issues"]))
        self.data["integrity"] = check
        return self.data


def normalize_record(record, *, source, service=None, as_of=None):
    """Typed record bridge for search, agents and calculations; unknown keys stay in raw."""
    if not isinstance(record, dict):
        raise ValueError("record must be an object")
    b = _Bundle(record, source, service, as_of=as_of)
    resolutions = {}
    for kind in KINDS:
        values = record.get(kind)
        if values is None:
            continue
        if not isinstance(values, list):
            values = [values]
        resolutions[kind] = []
        for pos, value in enumerate(values):
            mention = value if isinstance(value, dict) else dict(text=str(value))
            mention = dict(mention, kind=kind)
            result = b.service.resolve(mention, as_of=as_of or b.source.get("available_at"))
            text = str(mention.get("text", ""))
            m = mention_record(text, kind, b.source["id"], b.source["version"], f"/{kind}/{pos}",
                               raw=value, attributes=mention.get("attributes"))
            m["resolution"] = result
            b.data["mentions"].append(m)
            resolutions[kind].append(result)
    context = bind_context("context:" + digest([b.source["id"], record]), resolutions, source_ids=[b.source["id"]])
    b.set(context, "source", [b.source_entity])
    if b.date_entity:
        b.set(context, "date", [b.date_entity])
    b.data["contexts"].append(context)
    functions = {"quantities": normalize_quantity, "doses": normalize_dose,
                 "effects": normalize_effect, "dates": normalize_date,
                 "money": normalize_money, "populations": normalize_population,
                 "identifiers": normalize_identifier, "therapy_lines": normalize_therapy_line}
    for key, function in functions.items():
        values = record.get(key, [])
        if not isinstance(values, list):
            values = [values]
        for pos, value in enumerate(values):
            try:
                if key == "quantities" and isinstance(value, dict):
                    out = function(value.get("value"), value.get("unit"), locale=value.get("locale"))
                elif key == "money" and isinstance(value, dict):
                    out = function(value, locale=value.get("locale"))
                elif key == "identifiers" and isinstance(value, dict):
                    out = function(value.get("value"), value.get("namespace"))
                else:
                    out = function(value)
            except (TypeError, ValueError, KeyError) as error:
                out = dict(raw=deepcopy(value), status="invalid", value=None, issues=[str(error)])
            b.claim(value, out, context, f"/{key}/{pos}", key)
    b.data["uninterpreted_fields"] = sorted(set(record) - set(KINDS) - set(functions))
    return b.finish()


def normalize_ctgov(payload, *, source, service=None, as_of=None):
    if not isinstance(payload, dict):
        raise ValueError("CT.gov snapshot must be an object")
    b = _Bundle(payload, source, service, as_of=as_of)
    p = payload.get("protocolSection") or {}
    nct = (p.get("identificationModule") or {}).get("nctId")
    nct_check = normalize_identifier(nct, "clinicaltrials.gov")
    protocol = b.add("protocol", nct or "[NCT unavailable]", "/protocolSection/identificationModule",
        identifiers=[dict(namespace="clinicaltrials.gov", value=nct, status="asserted")] if isinstance(nct, str) else [],
        attributes=dict(registry_id=nct_check, identity_eligible=False))
    root = b.context("/")
    b.set(root, "protocol", [protocol])
    conditions = (p.get("conditionsModule") or {}).get("conditions") or []
    for pos, condition in enumerate(conditions):
        if not isinstance(condition, str):
            b.data["diagnostics"].append(dict(code="non_string_condition", locator=f"/protocolSection/conditionsModule/conditions/{pos}"))
            continue
        m = b.mention(condition, "indication", f"/protocolSection/conditionsModule/conditions/{pos}")
        if m["resolution"]["canonical_id"]:
            slot = root["slots"]["indication"]
            b.set(root, "indication", slot["entity_ids"] + [m["resolution"]["canonical_id"]])
    eligibility = p.get("eligibilityModule") or {}
    cohort = b.add("cohort", "Registered eligibility: " + str(nct), "/protocolSection/eligibilityModule",
        attributes=dict(protocol_id=protocol, population_role="eligibility_not_analyzed_population",
                        raw_criteria=deepcopy(eligibility), identity_eligible=False))
    b.set(root, "cohort", [cohort])
    enrollment = (p.get("designModule") or {}).get("enrollmentInfo") or {}
    if enrollment:
        b.claim(enrollment, normalize_population(dict(count=enrollment.get("count"),
                unit="participants", population_type=enrollment.get("type"), protocol_id=nct,
                denominator_role="registered_enrollment")), root,
                "/protocolSection/designModule/enrollmentInfo", "enrollment")
    mod = p.get("armsInterventionsModule") or {}
    by_name = defaultdict(list)
    intervention_entities = {}
    for pos, row in enumerate(mod.get("interventions") or []):
        path = f"/protocolSection/armsInterventionsModule/interventions/{pos}"
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            b.data["diagnostics"].append(dict(code="unparsed_intervention_preserved_in_raw", locator=path))
            continue
        name, typ = row["name"], row.get("type")
        kind = "combination" if typ == "COMBINATION_PRODUCT" else "product"
        attributes = dict(protocol_id=protocol, source_intervention_type=typ, identity_eligible=False)
        if re.search(r"\bCAR[- ]?T\b|\bCAR[- ]?NK\b|\bTCR[- ]?T\b", name, re.I):
            attributes["modality"] = "cell_therapy"
        m = b.mention(name, kind, path, raw=row, attributes=attributes)
        eid = b.add(kind, name, path, attributes=dict(attributes, raw_aliases=row.get("otherNames", [])))
        intervention_entities[pos] = eid
        by_name[lexical_key(name)].append(eid)
        m["source_entity_id"] = eid
        # Other names remain attached to this exact row; they are not global synonyms.
        for j, alias in enumerate(row.get("otherNames") or []):
            if isinstance(alias, str):
                a = b.mention(alias, kind, path + f"/otherNames/{j}", raw=alias, attributes=attributes)
                a["source_entity_id"] = eid
                a["alias_scope"] = "source_intervention_only"
    arms_by_name = defaultdict(list)
    for pos, row in enumerate(mod.get("armGroups") or []):
        path = f"/protocolSection/armsInterventionsModule/armGroups/{pos}"
        if not isinstance(row, dict):
            b.data["diagnostics"].append(dict(code="unparsed_arm_preserved_in_raw", locator=path))
            continue
        arm = b.add("study_arm", row.get("label"), path, attributes=dict(
            protocol_id=protocol, arm_id=str(pos), table_id="protocol", role=row.get("type"),
            identity_eligible=False))
        arms_by_name[lexical_key(row.get("label"))].append(arm)
        members, uncertain = [], []
        for declared in row.get("interventionNames") or []:
            if not isinstance(declared, str):
                uncertain.append(declared)
                continue
            # Remove only the registry's documented type prefix, never a slash.
            name = re.sub(r"^(Drug|Biological|Combination Product|Genetic|Other|Device|Procedure|Radiation|Behavioral|Dietary Supplement|Diagnostic Test):\s*", "", declared, flags=re.I)
            candidates = by_name.get(lexical_key(name), [])
            if len(candidates) == 1:
                members.extend(candidates)
            else:
                uncertain.append(dict(label=declared, candidates=candidates))
        context = b.context(path)
        b.set(context, "protocol", [protocol])
        b.set(context, "study_arm", [arm])
        b.set(context, "cohort", [cohort])
        if len(set(members)) > 1 and not uncertain:
            combination = b.add("combination", row.get("label") or "Source regimen", path + "/regimen",
                attributes=dict(components=sorted(members), protocol_id=protocol, arm_id=arm, identity_eligible=False))
            b.set(context, "combination", [combination])
            for member in members:
                b.data["relations"].append(dict(subject=combination, predicate="has_component",
                    object=member, source_ids=[b.source["id"]]))
        elif len(members) == 1 and not uncertain:
            b.set(context, b.entities[members[0]]["kind"], members)
        else:
            context["composition_hypotheses"] = uncertain
            b.data["diagnostics"].append(dict(code="arm_composition_unresolved", locator=path))
        context["source_arm_description"] = deepcopy(row.get("description"))
    results = payload.get("resultsSection") or {}
    outcome_rows = (results.get("outcomeMeasuresModule") or {}).get("outcomeMeasures") or []
    for pos, row in enumerate(outcome_rows):
        path = f"/resultsSection/outcomeMeasuresModule/outcomeMeasures/{pos}"
        if not isinstance(row, dict):
            continue
        endpoint = b.add("outcome", row.get("title"), path, attributes=dict(
            outcome_type=row.get("type"), timepoint=row.get("timeFrame"), protocol_id=protocol,
            raw_unit=row.get("unitOfMeasure"), identity_eligible=False))
        group_ids = defaultdict(list)
        for j, group in enumerate(row.get("groups") or []):
            if not isinstance(group, dict):
                continue
            gid = group.get("id")
            entity = b.add("study_arm", group.get("title"), path + f"/groups/{j}",
                attributes=dict(protocol_id=protocol, arm_id=gid, table_id=path, identity_eligible=False))
            if isinstance(gid, str) and gid:
                group_ids[gid].append(entity)
            else:
                b.data["diagnostics"].append(dict(code="invalid_result_group_id", locator=path + f"/groups/{j}"))
            candidates = arms_by_name.get(lexical_key(group.get("title")), [])
            for candidate in candidates:
                b.data["relations"].append(dict(subject=entity, predicate="label_matches_arm",
                    object=candidate, source_ids=[b.source["id"]], identity_eligible=False))
        for j, analysis in enumerate(row.get("analyses") or []):
            context = b.context(path + f"/analyses/{j}")
            b.set(context, "protocol", [protocol])
            b.set(context, "outcome", [endpoint])
            raw_ids = analysis.get("groupIds") if isinstance(analysis, dict) else None
            ids = raw_ids if isinstance(raw_ids, list) else []
            valid_ids = isinstance(raw_ids, list) and all(isinstance(gid, str) and gid for gid in ids)
            known = [group_ids[gid][0] for gid in ids if isinstance(gid, str) and gid and len(group_ids.get(gid, [])) == 1]
            unique_pair = valid_ids and len(ids) == 2 and len(set(ids)) == 2 and len(known) == 2
            b.set(context, "study_arm", known, status="known" if unique_pair else "ambiguous")
            context["result_group_ids_in_source_order"] = deepcopy(raw_ids)
            context["cohort_role"] = "analysis_population_unverified"
            effect = dict(analysis) if isinstance(analysis, dict) else {}
            effect.update(measure=effect.get("paramType"), estimate=effect.get("paramValue"),
                          ci_low=effect.get("ciLowerLimit"), ci_high=effect.get("ciUpperLimit"),
                          ci_pct=effect.get("ciPctValue"), endpoint=row.get("title"),
                          timeframe=row.get("timeFrame"), outcome_unit=row.get("unitOfMeasure"),
                          reference_group=None, comparator=None, group_ids_in_source_order=deepcopy(ids))
            normalized = normalize_effect(effect)
            if normalized.get("measure") not in ("HR", "RR", "OR", "IRR", "SMD") and row.get("unitOfMeasure"):
                normalized = normalize_effect(dict(effect, unit=row["unitOfMeasure"]))
            normalized.setdefault("context", {})["outcome_unit"] = row.get("unitOfMeasure")
            normalized["attribution_status"] = "table_groups_only" if unique_pair else "ambiguous_table_groups"
            normalized["benefit"] = None
            b.claim(analysis, normalized, context, path + f"/analyses/{j}", "contrast")
    adverse = results.get("adverseEventsModule") or {}
    safety_rows = adverse.get("eventGroups") or []
    safety_ids = Counter(row.get("id") for row in safety_rows if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"])
    for pos, row in enumerate(safety_rows):
        if not isinstance(row, dict):
            continue
        path = f"/resultsSection/adverseEventsModule/eventGroups/{pos}"
        context = b.context(path)
        group = b.add("study_arm", row.get("title"), path, attributes=dict(
            protocol_id=protocol, arm_id=row.get("id"), table_id="/resultsSection/adverseEventsModule",
            identity_eligible=False))
        b.set(context, "protocol", [protocol])
        gid = row.get("id")
        id_unique = isinstance(gid, str) and bool(gid) and safety_ids[gid] == 1
        b.set(context, "study_arm", [group], status="known" if id_unique else "ambiguous")
        if not id_unique:
            b.data["diagnostics"].append(dict(code="duplicate_or_invalid_safety_group_id", locator=path))
        # Do not reuse identically named IDs from an outcome table.
        normalized = normalize_population(dict(affected=row.get("seriousNumAffected"),
            at_risk=row.get("seriousNumAtRisk"), unit="participants", protocol_id=nct,
            population_type="safety", timepoint=adverse.get("timeFrame")))
        b.claim(row, normalized, context, path, "safety_counts")
    b.data["coverage"] = dict(intervention_rows=len(mod.get("interventions") or []),
        intervention_occurrences=len(intervention_entities),
        raw_protocol_and_results_retained=True, structured_projection_complete=False,
        limitation="No free-text eligibility/arm disambiguation; analysis populations and therapy lines require evidence.")
    return b.finish()


def normalize_dossier(card, *, source, service=None, as_of=None):
    """Preserve existing admission semantics; normalization never promotes a claim."""
    b = _Bundle(card, source, service, as_of=as_of)
    if card.get("name"):
        b.mention(card["name"], "product", "/name")
    for pos, claim in enumerate((card.get("evidence") or {}).get("claims") or []):
        context = b.context(f"/evidence/claims/{pos}")
        context["legacy_scope"] = claim.get("scope")
        context["source_admission_ready"] = False
        context["legacy_source"] = deepcopy(claim.get("source"))
        normalized = normalize_effect(claim.get("value", {})) if claim.get("kind") == "contrast" else normalize_population(claim.get("value", {}))
        row = b.claim(claim, normalized, context, f"/evidence/claims/{pos}", claim.get("kind", "unclassified"))
        row["upstream_claim_id"] = claim.get("id")
        row["upstream_scope_preserved"] = claim.get("scope")
        row["upstream_provenance_preserved"] = deepcopy(claim.get("source"))
        row["requires_existing_dossier_evidence_gate"] = True
    b.data["coverage"] = dict(raw_dossier_retained=True, admission_promotions=0,
        limitation="Source-table arm and cohort verification remains with dossier_evidence and clinical_arm_scope.")
    return b.finish()
