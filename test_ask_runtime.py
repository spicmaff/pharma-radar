import json
from pathlib import Path
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import subprocess

import ask_runtime
import query_engine
import query_replay
import store


class QueryRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.enterContext(patch.object(store, "DATA", self.data))

    def test_native_meters_and_archive_projection(self):
        node = self.data / "node_modules/node-llama-cpp/dist/index.js"
        node.parent.mkdir(parents=True)
        node.touch()
        (self.data / "model.gguf").touch()
        used = subprocess.CompletedProcess([], 0, 'RADAR_USAGE:{"input_tokens":19,"output_tokens":4,"loaded_model":"Qwen3 4B Instruct Awq"}\nRADAR:"answer"\n', '')
        question = {"id": "a" * 32, "question": "архив", "state": "done"}
        query_engine.save(question)
        before = query_engine.path(question["id"]).read_bytes()
        archive = query_engine.dispatch("read", {"id": question["id"]})
        self.assertEqual(archive["runtime"]["model"]["state"], "unknown_legacy")
        self.assertEqual(query_engine.path(question["id"]).read_bytes(), before)

        @ask_runtime.tracked
        def ask(x, root):
            return ask_runtime.infer("system", "prompt", 10, stage="query_term", directory=root,
                                     script=self.data / "model.mjs", lock=threading.Lock())

        fresh = [{}, {}]
        with patch("ask_runtime.subprocess.run", return_value=used), ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(ask, fresh[0], self.data)
            two = pool.submit(ask, fresh[1], self.data/"missing")
            self.assertEqual((one.result(), two.result()), ("answer", ""))
        self.assertEqual([x["runtime"]["model"]["state"] for x in fresh], ["used", "unavailable"])
        measured = fresh[0]["runtime"]["model"]["calls"][0]
        self.assertEqual((measured["input_tokens"], measured["output_tokens"], measured["stage"]), (19, 4, "query_term"))
        self.assertEqual(fresh[0]["runtime"]["model"]["loaded_model"], "Qwen3 4B Instruct Awq")
        self.assertNotIn("input_tokens", fresh[1]["runtime"]["model"]["calls"][0])
        self.assertEqual(len(fresh[0]["runtime"]["model"]["calls"]), 1)
        error = {}
        with patch("ask_runtime.subprocess.run", side_effect=subprocess.TimeoutExpired("node", 90)):
            self.assertEqual(ask(error, self.data), "")
        self.assertEqual(error["runtime"]["model"]["state"], "failed")

    def test_pending_unused_and_projection(self):
        @ask_runtime.tracked
        def finish(x):
            self.assertEqual(ask_runtime.public(x)["model"]["state"], "pending")
            x["state"] = "done"
        q = {"state":"search"}
        finish(q)
        self.assertEqual(ask_runtime.public(q)["model"], {"backend":"node-llama-cpp", "label":"Qwen3-4B", "state":"not_used", "calls":[]})

    def test_explicit_replay_only_links_to_finished_matching_child(self):
        parent, child = "a"*32, "b"*32
        text = "исходный запрос"
        old = {"id":parent, "question":text, "state":"done"}
        query_engine.save(old)
        before = query_engine.path(parent).read_bytes()
        self.assertEqual(query_replay.original({"parent":parent}, "уточнение", query_engine.read), (parent,None))
        self.assertEqual(query_replay.original({"replay_of":parent}, text, query_engine.read), (None,parent))
        with self.assertRaises(ValueError):
            query_replay.original({"replay_of":parent}, "иной вопрос", query_engine.read)
        saved = {"id":child,"replay_of":parent,"question":text,"state":"done","created":"2026-12-04","items":[{"name":"x"}]}
        query_engine.save(saved)
        query_replay.link(self.data, saved)
        self.assertNotIn("corrected_run_id", query_engine.dispatch("read", {"id":parent}))
        directory = self.data/"decisions-v5"/child
        directory.mkdir(parents=True)
        (directory/"status.json").write_text(json.dumps({"state":"done","done":1}))
        self.assertEqual(query_engine.dispatch("read", {"id":parent})["corrected_run_id"], child)
        self.assertEqual(query_engine.path(parent).read_bytes(), before)

    def test_completed_replays_link_forward_without_rewriting_siblings(self):
        root, first, second = (char * 32 for char in 'abc')
        base = {"question": "один заданный вопрос", "state": "done"}
        query_engine.save(dict(base, id=root))
        for day, ident in enumerate((first, second), 1):
            child = dict(base, id=ident, replay_of=root, created=f"2026-12-0{day}", profiles=[{"id":"example"}])
            query_engine.save(child)
            query_replay.link(self.data, child)
        before = query_engine.path(first).read_bytes()
        for ident in (root, first):
            self.assertEqual(query_engine.dispatch("read", {"id":ident})["corrected_run_id"], second)
        self.assertNotIn("corrected_run_id", query_engine.dispatch("read", {"id":second}))
        self.assertEqual(query_engine.path(first).read_bytes(), before)
