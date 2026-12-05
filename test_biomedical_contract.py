"""Synthetic malformed-input and provenance regression tests; no clinical evidence."""
import base64
from copy import deepcopy
import hashlib
import json
import unittest

from biomedical_normalization.contract import (
    VERSION, SCHEMA, SCHEMA_HASH, canonical_json, digest, empty_context,
    source_eligible, validate_bundle, validate_catalog,
)


def source(**updates):
    row = dict(id="fixture-source", url="urn:synthetic:contract-validation",
               version="fixture-v1", available_at="2024-01-01",
               license="project-authored synthetic specimens", status="verified",
               synthetic=True, scope="test_fixture_only")
    row.update(updates)
    return row


def catalog():
    return dict(schema_version=VERSION, sources=[source()], relations=[],
        entities=[dict(id="mol:fixture", kind="molecule", label="Synthetic Alpha",
            source_ids=["fixture-source"], attributes={}, aliases=[],
            identifiers=[dict(namespace="local", value="fixture", scope="test",
                              status="asserted", source_ids=["fixture-source"])])])


def bundle():
    row = catalog()
    row["mentions"] = [dict(id="mention:fixture", text="Synthetic Alpha", kind="molecule",
        source_id="fixture-source", source_version="fixture-v1", locator="/interventions/0",
        raw=dict(name="Synthetic Alpha", unrecognized=["retained", None]),
        resolution=dict(status="resolved", canonical_id="mol:fixture",
            evidence_source_ids=["fixture-source"],
            candidates=[dict(entity_id="mol:fixture", evidence_source_ids=["fixture-source"])],
            alternatives=[dict(entity_id="mol:fixture")]))]
    context = empty_context("ctx:fixture", source_ids=["fixture-source"])
    context["slots"]["molecule"] = dict(status="known", entity_ids=["mol:fixture"], source_ids=["fixture-source"])
    context["mention_ids"] = ["mention:fixture"]
    row["contexts"] = [context]
    row["claims"] = [dict(id="claim:fixture", context_id="ctx:fixture",
        source_id="fixture-source", locator="/results/0", raw=dict(value=None),
        mention_ids=["mention:fixture"], entity_ids=["mol:fixture"],
        normalized=dict(status="unknown", value=None))]
    row["raw"] = dict(original=[1, None, "исходный"], future=dict(x=False))
    row["manifest"] = dict(raw_retained=True, input_canonical_sha256=digest(row["raw"]))
    return row


class ContractShapeTests(unittest.TestCase):
    def assertInvalid(self, value, validator=validate_catalog):
        result = validator(value)
        self.assertIs(result["valid"], False, value)
        self.assertIsInstance(result["issues"], list)
        self.assertTrue(result["issues"])

    def test_empty_catalog_and_bundle_are_valid(self):
        empty = dict(schema_version=VERSION, entities=[], sources=[], relations=[])
        self.assertTrue(validate_catalog(empty)["valid"])
        self.assertTrue(validate_bundle(empty)["valid"])
        self.assertEqual(SCHEMA_HASH, digest(SCHEMA))

    def test_top_level_json_scalars_and_arrays_return_issues(self):
        for raw in (None, [], ["catalog"], "", "text", 0, 1.2, True, False):
            with self.subTest(raw=raw):
                self.assertInvalid(raw)
                self.assertInvalid(raw, validate_bundle)

    def test_required_catalog_fields_and_malformed_collections(self):
        for name in ("schema_version", "entities", "sources", "relations"):
            row = catalog()
            del row[name]
            with self.subTest(missing=name):
                self.assertInvalid(row)
        for name in ("entities", "sources", "relations", "mentions", "contexts", "claims"):
            for value in (None, {}, "", 42, False):
                row = catalog()
                row[name] = value
                with self.subTest(field=name, value=value):
                    self.assertInvalid(row, validate_bundle)

    def test_non_object_rows_and_unhashable_ids_never_raise(self):
        for name in ("sources", "entities", "relations", "mentions", "contexts", "claims"):
            for bad in (None, "row", [], {}, {"id": []}, {"id": {}}, {"id": True}):
                row = catalog()
                row[name] = [bad]
                with self.subTest(field=name, value=bad):
                    self.assertInvalid(row, validate_bundle)

    def test_required_source_metadata_types_and_empty_verified_fields(self):
        for key in ("id", "url", "version", "available_at", "license", "status"):
            row = catalog()
            del row["sources"][0][key]
            self.assertInvalid(row)
        for key in ("id", "url", "version", "license", "status", "available_at"):
            for bad in ({}, [], 1, True):
                row = catalog()
                row["sources"][0][key] = bad
                with self.subTest(field=key, bad=bad):
                    self.assertInvalid(row)
        for key in ("id", "url", "version", "license"):
            for bad in ("", " \t "):
                row = catalog()
                row["sources"][0][key] = bad
                self.assertInvalid(row)

    def test_explicit_unknown_date_is_structural_not_identity_authority(self):
        for status in ("verified", "unverified", "withdrawn"):
            row = catalog()
            row["sources"][0].update(available_at=None, status=status)
            verdict = validate_catalog(row)
            self.assertTrue(verdict["valid"], verdict["issues"])
            eligible, issues = source_eligible(row["sources"][0], allow_synthetic=True)
            self.assertFalse(eligible)
            self.assertIn("source_availability_unknown", issues)
        row = catalog()
        row["sources"][0].update(url="", version="", license="", available_at=None, status="unverified")
        self.assertTrue(validate_catalog(row)["valid"])
        self.assertFalse(source_eligible(row["sources"][0], allow_synthetic=True)[0])

    def test_partial_dates_and_timezone_aware_precision(self):
        good = (None, "2024", "2024-02", "2024-02-29", "2024-02-29T12:05:07Z",
                "2024-02-29T15:05:07.123456+03:00")
        bad = ("", "0000", "2024\n", "2024-00", "2024-13", "2023-02-29", "2024-02-31",
               "2024-02-29T12:05:07", "2024-W01-1", "2024-02-29T99:00:00Z")
        for value in good:
            row = catalog()
            row["sources"][0]["available_at"] = value
            self.assertTrue(validate_catalog(row)["valid"], value)
        for value in bad:
            for field in ("available_at", "retrieved_at"):
                row = catalog()
                row["sources"][0][field] = value
                with self.subTest(field=field, value=value):
                    self.assertInvalid(row)

    def test_entity_required_fields_and_alias_identifier_shapes(self):
        cases = [
            {"kind": "form"}, {"label": " "}, {"attributes": []}, {"aliases": None},
            {"aliases": ["A"]}, {"aliases": [{"text": "A"}]},
            {"aliases": [{"text": "A", "relation": "sameAs"}]},
            {"aliases": [{"text": "A", "relation": "exact", "language": 123}]},
            {"identifiers": "local:1"}, {"identifiers": [{}]},
            {"identifiers": [{"namespace": "local", "value": 1}]},
            {"identifiers": [{"namespace": "local", "value": "a", "status": "active"}]},
            {"identifiers": [{"namespace": "local", "value": "a", "scope": {}}]},
        ]
        for change in cases:
            row = catalog()
            row["entities"][0].update(change)
            with self.subTest(change=change):
                self.assertInvalid(row)
        for field in ("id", "label", "kind", "source_ids"):
            row = catalog()
            del row["entities"][0][field]
            self.assertInvalid(row)

    def test_source_reference_arrays_include_identifiers_and_aliases(self):
        for target in ("entity", "identifier", "alias"):
            for bad in ("fixture-source", [None], [{}], ["missing"], ["fixture-source"] * 2):
                row = catalog()
                ent = row["entities"][0]
                ent["aliases"] = [dict(text="Alternative", relation="related")]
                location = ent if target == "entity" else ent["identifiers"][0] if target == "identifier" else ent["aliases"][0]
                location["source_ids"] = bad
                with self.subTest(target=target, bad=bad):
                    self.assertInvalid(row)

    def test_relation_external_flag_must_be_boolean_and_subject_local(self):
        good = dict(subject="mol:fixture", predicate="skos:relatedMatch",
                    object="external:9", external=True, source_ids=["fixture-source"])
        row = catalog()
        row["relations"] = [good]
        self.assertTrue(validate_catalog(row)["valid"])
        for patch in ({"external": "true"}, {"external": 1}, {"external": False},
                      {"subject": "external:9"}, {"subject": []}, {"object": {}},
                      {"predicate": None}, {"source_ids": "fixture-source"}):
            changed = deepcopy(row)
            changed["relations"][0].update(patch)
            with self.subTest(patch=patch):
                self.assertInvalid(changed)

    def test_duplicate_ids_rejected_without_overwriting_raw(self):
        for field in ("entities", "sources"):
            row = catalog()
            row[field].append(deepcopy(row[field][0]))
            before = deepcopy(row)
            self.assertInvalid(row)
            self.assertEqual(row, before)

    def test_non_json_extensions_rejected_without_exception(self):
        for raw in (float("nan"), float("inf"), (1, 2), {1: "not-string-key"}, b"bytes"):
            row = catalog()
            row["future_extension"] = raw
            self.assertInvalid(row)
        row = catalog()
        row["loop"] = row
        self.assertInvalid(row)
        self.assertInvalid(row, validate_bundle)


class BundleReferenceTests(unittest.TestCase):
    assertInvalid = ContractShapeTests.assertInvalid

    def test_valid_bundle_roundtrip_preserves_every_raw_extension(self):
        row = bundle()
        before = canonical_json(row)
        result = validate_bundle(row)
        self.assertTrue(result["valid"], result["issues"])
        self.assertEqual(canonical_json(row), before)
        self.assertEqual((result["mentions"], result["contexts"], result["claims"]), (1, 1, 1))

    def test_missing_raw_source_version_and_locator_are_invalid(self):
        for collection in ("mentions", "claims"):
            for field in ("raw", "source_id", "locator"):
                row = bundle()
                del row[collection][0][field]
                self.assertInvalid(row, validate_bundle)
        for change in ({"source_id": {}}, {"source_version": "wrong"}, {"locator": ""},
                       {"text": None}, {"kind": "not-a-kind"}, {"resolution": []}):
            row = bundle()
            row["mentions"][0].update(change)
            self.assertInvalid(row, validate_bundle)

    def test_resolution_references_and_semantic_type(self):
        for change in ({"canonical_id": "missing"}, {"canonical_id": []},
                       {"canonical_id": None}, {"status": "unresolved"},
                       {"evidence_source_ids": ["missing"]},
                       {"alternatives": ["not object"]}, {"candidates": {}},
                       {"candidates": [{"entity_id": "missing"}]},
                       {"alternatives": [{"entity_id": "mol:fixture", "source_ids": "fixture-source"}]}):
            row = bundle()
            row["mentions"][0]["resolution"].update(change)
            self.assertInvalid(row, validate_bundle)
        row = bundle()
        row["mentions"][0]["kind"] = "product"
        self.assertInvalid(row, validate_bundle)

    def test_context_slots_shape_and_type_boundaries(self):
        for change in (None, [], {}):
            row = bundle()
            row["contexts"][0]["slots"] = change
            self.assertInvalid(row, validate_bundle)
        for slot in (None, {}, {"status": "known", "entity_ids": [], "source_ids": []},
                     {"status": "unknown", "entity_ids": ["mol:fixture"], "source_ids": []},
                     {"status": "known", "entity_ids": ["missing"], "source_ids": []},
                     {"status": "known", "entity_ids": "mol:fixture", "source_ids": []},
                     {"status": "known", "entity_ids": ["mol:fixture"], "source_ids": ["missing"]}):
            row = bundle()
            row["contexts"][0]["slots"]["molecule"] = slot
            self.assertInvalid(row, validate_bundle)
        row = bundle()
        row["contexts"][0]["slots"]["product"] = dict(
            status="known", entity_ids=["mol:fixture"], source_ids=["fixture-source"])
        self.assertInvalid(row, validate_bundle)
        row = bundle()
        row["contexts"][0]["slots"]["molecule"]["status"] = "ambiguous"
        self.assertTrue(validate_bundle(row)["valid"])

    def test_crossrefs_between_mentions_contexts_claims_checked(self):
        for collection, field in (
            ("mentions", "context_ids"), ("mentions", "claim_ids"),
            ("contexts", "mention_ids"), ("contexts", "claim_ids"), ("contexts", "source_ids"),
            ("claims", "mention_ids"), ("claims", "entity_ids"), ("claims", "related_claim_ids"),
        ):
            row = bundle()
            row[collection][0][field] = ["missing"]
            with self.subTest(collection=collection, field=field):
                self.assertInvalid(row, validate_bundle)
        for field in ("context_id", "source_id"):
            row = bundle()
            row["claims"][0][field] = ["unhashable"]
            self.assertInvalid(row, validate_bundle)

    def test_claim_duplicates_and_wrong_version_are_invalid(self):
        row = bundle()
        row["claims"].append(deepcopy(row["claims"][0]))
        self.assertInvalid(row, validate_bundle)
        row = bundle()
        row["claims"][0]["source_version"] = "another-snapshot"
        self.assertInvalid(row, validate_bundle)

    def test_manifest_cannot_assert_raw_retention_or_hash_after_loss(self):
        row = bundle()
        del row["raw"]
        self.assertInvalid(row, validate_bundle)
        row = bundle()
        row["raw"]["original"].append("changed after normalization")
        self.assertInvalid(row, validate_bundle)
        row = bundle()
        row["manifest"]["raw_retained"] = "true"
        self.assertInvalid(row, validate_bundle)

    def test_raw_import_snapshot_hash_encoding_and_length(self):
        specimen = b'{"future_field":[1,2],"name":"Synthetic"}\n'
        row = catalog()
        row["raw_import"] = dict(payload=dict(encoding="base64",
                value=base64.b64encode(specimen).decode("ascii")), hash_basis="original_bytes",
            sha256=hashlib.sha256(specimen).hexdigest(), byte_length=len(specimen))
        self.assertTrue(validate_catalog(row)["valid"])
        for patch in ({"sha256": "0"*64}, {"byte_length": len(specimen)+1},
                      {"hash_basis": "canonical_json_utf8"},
                      {"payload": {"encoding": "base64", "value": "not base64"}},
                      {"payload": {"encoding": "utf-8"}}, {"payload": None}):
            bad = deepcopy(row)
            bad["raw_import"].update(patch)
            self.assertInvalid(bad)


class SchemaParityTests(unittest.TestCase):
    def test_structural_examples_agree_with_json_schema_format_assertions(self):
        import jsonschema
        jsonschema.Draft202012Validator.check_schema(SCHEMA)
        validator = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker())
        samples = [catalog(), bundle(), None, [], {}, dict(catalog(), entities=None)]
        for field, value in (("url", {}), ("available_at", None), ("available_at", "2024"),
                             ("available_at", "2023-02-29"), ("available_at", "2024-02-29T13:00:00Z"),
                             ("available_at", "2024-02-29T13:00:00")):
            row = catalog()
            row["sources"][0][field] = value
            samples.append(row)
        for key, value in (("contexts", [{"id": "c", "slots": None}]), ("claims", ["bad"]),
                           ("mentions", [{"id": "m", "text": "A"}])):
            samples.append(dict(catalog(), **{key: value}))
        for raw in samples:
            with self.subTest(raw=raw):
                self.assertEqual(not list(validator.iter_errors(raw)), validate_bundle(raw)["valid"])

    def test_cross_record_references_require_semantic_validator(self):
        import jsonschema
        raw = bundle()
        raw["claims"][0]["mention_ids"] = ["absent"]
        jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker()).validate(raw)
        self.assertFalse(validate_bundle(raw)["valid"])


if __name__ == "__main__":
    unittest.main()
