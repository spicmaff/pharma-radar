"""Read-only links from an archived question to completed, explicitly requested replays."""
import hashlib
import json
import os
import re

_VALID = re.compile(r"[0-9a-f]{32}")


def original(body, question, read):
    origin = body.get("replay_of")
    parent = body.get("parent")
    old = read(origin or parent) if origin or parent else {}
    if origin and (parent and parent != origin or old.get("question", "").strip() != question):
        raise ValueError("Для повтора нужен тот же текст исходного вопроса.")
    if origin or (parent and old.get("question", "").strip() == question):
        return None, origin or parent
    return parent, None


def fingerprint(text):
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def link(data, question):
    origin, child = question.get("replay_of"), question["id"]
    if not origin or question.get("state") != "done" or not (question.get("profiles") or question.get("items")):
        return
    if not all(isinstance(s, str) and _VALID.fullmatch(s) for s in (origin, child)) or origin == child:
        return
    directory = data / "question-replays" / origin
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    pointer = directory / child
    tmp = pointer.with_suffix(".tmp")
    with open(tmp, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
        json.dump({"created": question["created"], "text_hash": fingerprint(question["question"]),
                   "profiles": bool(question.get("profiles"))}, f)
    tmp.replace(pointer)


def corrected(data, question):
    current = question["id"]
    origin = question.get("replay_of") or current
    if not isinstance(origin, str) or not _VALID.fullmatch(origin):
        return None
    directory = data / "question-replays" / origin
    if not directory.is_dir():
        return None
    matches = []
    text_hash = fingerprint(question["question"])
    for pointer in directory.iterdir():
        child = pointer.name
        if not _VALID.fullmatch(child) or child in (current, origin):
            continue
        try:
            info = json.loads(pointer.read_bytes())
            if current != origin and info.get("created", "") <= question.get("created", ""):
                continue
            if info.get("text_hash") != text_hash or not (data / "questions" / (child + ".json")).is_file():
                continue
            if not info.get("profiles"):
                status = json.loads((data / "decisions-v5" / child / "status.json").read_bytes())
                if status.get("state") != "done" or not status.get("done"):
                    continue
            matches.append((info["created"], child))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return max(matches)[1] if matches else None
