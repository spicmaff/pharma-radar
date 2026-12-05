#!/usr/bin/env python3
"""Read-only, bounded cross-branch inventory. Never imports project runtime.

Git ancestry, patch equivalence and exact file equality are separate evidence.
Only a NEW JSON below this cycle's results/inventory may be written. Existing
receipts, including initial.json, are never replaced. No tests/models/network
or git mutations are performed.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

BASE = "b1c48f6080d4ab053ed545072b7d8e1476258b21"
B94 = "b94f2f8fa43cac9c41442e28e26d2824d8872077"
TARGETS = (
    ("commercial", "815a788", "pro/commercial-compatibility-20261204"),
    ("clinical", "f47582a", "pro/clinical-intelligence"),
    ("retrieval", "263ac67", "pro/retrieval-coverage"),
    ("export_proof", "c485e5c", "repair/export-proof-20261204"),
    ("semantic_compiler", "ef1fd8b", "pro/semantic-query-compiler"),
    ("orchestra_primary", "1c706a", "pro/agentic-orchestra"),
    ("orchestra_adapter", "d4b1829", "pro/agentic-orchestra-conflict-scan-20261204"),
)
CHECKPOINTS = (
    "pro-clinical-compat2-f47582a/ACTIVE_CHECKPOINT.json",
    "pro-retrieval-coverage-af926cf/dossier-information-b94f2f8-20261204/ACTIVE_CHECKPOINT.json",
    "pro-agentic-orchestra/conflict-scan-20261204/ACTIVE_CHECKPOINT.json",
    "pro-semantic-query-compiler/ACTIVE_CHECKPOINT.json",
    "pro-integration-compatibility-20261204/ACTIVE_CHECKPOINT.json",
)
RECEIPTS = (
    'pro-clinical-compat2-f47582a/results/targeted-final/results.json',
    'pro-clinical-compat2-f47582a/results/implementation_commit.json',
    'pro-retrieval-coverage-af926cf/dossier-information-b94f2f8-20261204/results/final-tests/results.json',
    'pro-retrieval-coverage-af926cf/dossier-information-b94f2f8-20261204/results/browser-final/receipt.json',
    'pro-retrieval-coverage-af926cf/dossier-information-b94f2f8-20261204/results/final-code-identity.json',
    "pro-clinical-compat-8a1ef804/stage/review_clinical_compatibility/VALIDATION.json",
    "pro-agentic-orchestra/conflict-scan-20261204/results/accepted/receipt.json",
    "pro-agentic-orchestra/conflict-scan-20261204/results/final/receipt.json",
    "pro-agentic-orchestra/conflict-scan-20261204/delivery/FINDINGS.json",
    "pro-retrieval-coverage-af926cf/dossier-information-b94f2f8-20261204/results/sealed-tests/results.json",
    "pro-retrieval-coverage-af926cf/dossier-information-b94f2f8-20261204/results/unit-regression-r2/results.json",
    "integration-repair-20261204/qa/export-proof-repair-r4/green-receipt.json",
    "integration-repair-20261204/qa/export-proof-component-c485e5c/receipt.json",
)
ANCHORS = (
    ("0fdd55a", "result_dossier_service.py", ["_prepare", "dispatch"]),
    ("0fdd55a", "dossier_next_steps.py", ["build_next_steps"]),
    ("815a788", "commercial_bridge.py", ["_require_supported_market", "apply_snapshot_policy"]),
    ("815a788", "review12.py", ["review", "whatif"]),
    ("f47582a", "dossier_export.py", ["scoped_decision_card", "render"]),
    ("c485e5c", "execution_summary.py", []),
    ("d4b1829", "result_dossier_service.py", ["_load_saved", "_prepare", "dispatch"]),
    ("d4b1829", "result_dossier_contract.py", ["build_result_dossier", "_project_saved_card"]),
    ("d4b1829", "result_dossier_admission.py", ["require_admission", "verify_saved_clinical"]),
    ("f85b46c", "result_dossier_service.py", ["_prepare", "dispatch"]),
    ("f85b46c", "result_dossier_contract.py", ["_inventory_sources"]),
    ("f85b46c", "dossier_next_steps.py", ["build_next_steps"]),
    ("ef1fd8b", "biomedical_normalization/query_compiler/orchestra_bridge.py", ["request_from_contract", "guarded_components"]),
    ("ef1fd8b", "biomedical_normalization/query_compiler/contract.py", []),
    (BASE, "semantic_query.py", ["validate"]),
)
PAIRS = (("1bb3131", "7a2c630"), ("0a78e99", "6cae415"),
         ("bec4a14", "efd11a7"), ("d4b1829", "1c706a"))


def now():
    return datetime.now(timezone.utc).isoformat()


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


class Git:
    def __init__(self, repo):
        self.repo = Path(repo)
        self.env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
        self.trees = {}
        self.command_count = 0

    def run(self, *args, cwd=None, input_bytes=None, allow_one=False):
        self.command_count += 1
        completed = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(cwd or self.repo), *args],
            input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=self.env, timeout=30, check=False)
        if completed.returncode not in ({0, 1} if allow_one else {0}):
            raise RuntimeError("Read-only git command failed: " + repr(args)
                               + " " + completed.stderr.decode(errors="replace")[:2000])
        return completed

    def text(self, *args, **kwargs):
        return self.run(*args, **kwargs).stdout.decode("utf-8").strip()

    def resolve(self, ref):
        return self.text("rev-parse", "--verify", ref + "^{commit}")

    def tree(self, ref):
        sha = self.resolve(ref)
        if sha not in self.trees:
            result = {}
            raw = self.run("ls-tree", "-rz", "--full-tree", sha).stdout
            for record in raw.split(b"\0"):
                if not record:
                    continue
                metadata, path = record.split(b"\t", 1)
                mode, kind, oid = metadata.decode().split()
                result[path.decode()] = {"mode": mode, "kind": kind, "oid": oid}
            self.trees[sha] = result
        return self.trees[sha]

    def patch_id(self, ref):
        raw = self.run("show", "--format=", ref).stdout
        value = self.text("patch-id", "--stable", input_bytes=raw)
        return value.split()[0] if value else None


def refs(git):
    names = [entry[2] for entry in TARGETS] + [
        "main", "integration/conflict-audit-20261204",
        "integration/20261204-qualified", "pro/integration-compatibility-20261204"]
    return {name: git.resolve(name) for name in names}


def inspect_target(git, base, label, ref, owner_ref):
    target = git.resolve(ref)
    common = git.text("merge-base", base, target)
    base_tree, common_tree, target_tree = git.tree(base), git.tree(common), git.tree(target)
    changed = git.text("diff", "--name-only", common, target).splitlines()
    files = []
    for path in changed:
        before, current, other = common_tree.get(path), base_tree.get(path), target_tree.get(path)
        classification = ("exact_in_base" if current == other else
                          "owner_change_absent_from_base" if current == before else
                          "both_sides_diverged")
        files.append(dict(path=path, classification=classification, common=before,
                          base=current, target=other))
    cherry = []
    for line in git.text("cherry", base, target).splitlines():
        sign, sha = line.split()
        cherry.append(dict(commit=sha, patch_equivalent_in_base=(sign == "-")))
    return dict(label=label, requested_ref=ref, owner_ref=owner_ref, target=target,
                merge_base=common,
                is_ancestor=git.run("merge-base", "--is-ancestor", target, base,
                                   allow_one=True).returncode == 0,
                tree_equal=git.text("rev-parse", base + "^{tree}") ==
                           git.text("rev-parse", target + "^{tree}"),
                file_counts=dict(Counter(row["classification"] for row in files)),
                files=files, nonmerge_patch_comparison=cherry,
                caution="A plus patch is not proof every feature is absent; exact/divergent blobs must be inspected. Merge commits are not compared by git cherry.")


def read_json_record(path, include_content=True):
    observed = now()
    if not path.exists():
        return dict(path=str(path), observed_at=observed, exists=False)
    raw = path.read_bytes()
    if len(raw) > 256000:
        raise ValueError("JSON receipt exceeds bounded inventory limit: " + str(path))
    data = json.loads(raw)
    record = dict(path=str(path), observed_at=observed, exists=True,
                  bytes=len(raw), sha256=sha256(raw))
    if include_content:
        record["content"] = data
    return record


def inspect_worktree(git, path):
    observed = now()
    status = git.run("status", "--porcelain=v1", "--untracked-files=no", cwd=path).stdout.decode("utf-8").rstrip("\n")
    paths = git.text("diff", "--name-only", "--diff-filter=U", cwd=path).splitlines()
    unmerged = []
    for name in paths:
        raw = (Path(path) / name).read_bytes()
        text = raw.decode("utf-8")
        unmerged.append(dict(path=name, sha256=sha256(raw),
                             opening_markers=len(re.findall(r"^<<<<<<< ", text, re.M)),
                             closing_markers=len(re.findall(r"^>>>>>>> ", text, re.M))))
    return dict(path=str(path), observed_at=observed,
                head=git.text("rev-parse", "HEAD", cwd=path),
                tracked_status=status.splitlines(), unmerged_index=unmerged,
                interpretation="Unmerged index stages and text conflict markers are distinct. No staging, resolution, checkout or execution is performed.")


def anchors(git):
    result = []
    for ref, path, names in ANCHORS:
        raw = git.run("show", ref + ":" + path).stdout
        source = raw.decode()
        functions = [dict(name=node.name, first_line=node.lineno, last_line=node.end_lineno)
                     for node in ast.walk(ast.parse(source))
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and (not names or node.name in names)]
        result.append(dict(commit=git.resolve(ref), path=path,
                           blob=git.tree(ref)[path]["oid"], sha256=sha256(raw),
                           functions=functions,
                           schema_declarations=[dict(line=i + 1, text=line)
                                                for i, line in enumerate(source.splitlines())
                                                if re.match(r"^(SCHEMA|VERSION|BRIDGE_VERSION|SCHEMA_VERSION)\s*=", line)]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve()
    cycle = repo.parent
    if repo.name != "stage" or cycle.name != "pro-commercial-compatibility-round2-20261205":
        raise ValueError("This inventory is restricted to the named isolated cycle")
    output = args.output.resolve()
    allowed = (cycle / "results/inventory").resolve()
    if output.parent != allowed or output.name == "initial.json" or output.exists():
        raise ValueError("Output must be a NEW file directly in own results/inventory")
    if not allowed.is_dir():
        raise ValueError("The existing own inventory directory is required")
    git = Git(repo)
    observed_at = now()
    initial_refs = refs(git)
    baseline = git.resolve(BASE)
    rows = [inspect_target(git, baseline, label, ref, owner)
            for label, ref, owner in TARGETS]
    # Capture moving owners separately; keep the requested immutable pins above.
    for label, ref, owner in TARGETS:
        if initial_refs[owner] != git.resolve(ref):
            rows.append(inspect_target(git, baseline, label + "_observed_head",
                                       initial_refs[owner], owner))
    pair_rows = []
    for a, b in PAIRS:
        pa, pb = git.patch_id(a), git.patch_id(b)
        pair_rows.append(dict(a=git.resolve(a), b=git.resolve(b),
                              a_patch_id=pa, b_patch_id=pb, equivalent=(pa == pb)))
    cycles = cycle.parent
    owner_paths = [
        cycles / "pro-clinical-compat2-f47582a/stage",
        cycles / "pro-retrieval-coverage-af926cf/dossier-information-b94f2f8-20261204/stage",
        cycles / "pro-agentic-orchestra/conflict-scan-20261204/stage",
        cycles / "pro-semantic-query-compiler/stage",
        cycles / "pro-integration-compatibility-20261204/stage",
        cycles / "integration-repair-20261204/runtime/export-proof-stage",
    ]
    owner_trees = [inspect_worktree(git, path) for path in owner_paths]
    unified_owners = []
    for block in git.text("worktree", "list", "--porcelain").split("\n\n"):
        lines = block.splitlines()
        path = Path(lines[0].removeprefix("worktree "))
        if not path.is_dir():
            continue
        status = git.run("status", "--porcelain=v1", "--untracked-files=no",
                         "--", "unified_decision.py", cwd=path).stdout.decode("utf-8").rstrip("\n")
        if status:
            unified_owners.append(dict(path=str(path), status=status,
                                      sha256=sha256((path / "unified_decision.py").read_bytes())))
    original = read_json_record(allowed / "initial.json", include_content=False)
    original_data = json.loads((allowed / "initial.json").read_text())
    original["source_observed_at"] = original_data["observed_at"]
    original["selected_refs"] = {
        line.split(" ", 2)[0]: line.split(" ", 2)[1]
        for line in original_data["refs"].splitlines()
        if line.split(" ", 1)[0] in initial_refs}
    payload = dict(
        schema="pharma-round2-readonly-inventory/1", observed_at=observed_at,
        base=baseline, base_tree=git.text("rev-parse", baseline + "^{tree}"),
        b94_tree=git.text("rev-parse", B94 + "^{tree}"), initial_receipt=original,
        refs_at_start=initial_refs, targets=rows, patch_equivalent_owner_pairs=pair_rows,
        source_anchors=anchors(git), owner_worktrees=owner_trees,
        unified_decision_dirty_owners=unified_owners,
        checkpoints=[read_json_record(cycles / rel) for rel in CHECKPOINTS],
        receipts=[read_json_record(cycles / rel) for rel in RECEIPTS],
        execution_policy=dict(git_optional_locks="0", project_imports=0,
                              tests_executed=0, models_started=0, network_calls=0,
                              foreign_writes=0, git_mutations=0),
        limitations=[
            "Static contract comparisons plus existing owner receipts only; no merged runtime was executed.",
            "A dirty worktree/checkpoint records observed ownership, not a reservation for all future edits.",
            "Owner receipts qualify their recorded source and fixtures, not a new combined tree.",
            "Scientific/native completeness and production deployment are outside this inventory.",
        ])
    payload["refs_at_end"] = refs(git)
    payload["ref_changes_during_inventory"] = {
        key: dict(before=value, after=payload["refs_at_end"][key])
        for key, value in initial_refs.items() if value != payload["refs_at_end"][key]}
    payload["finished_at"] = now()
    payload["git_read_commands"] = git.command_count
    # Exclusive creation prevents accidental replacement of any existing receipt.
    with output.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    print(json.dumps(dict(output=str(output), sha256=sha256(output.read_bytes()),
                          targets=len(rows), git_read_commands=git.command_count,
                          ref_changes=payload["ref_changes_during_inventory"]),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
