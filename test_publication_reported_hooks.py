"""Actual ordinary hook with explicit manufactured HTTP response; no real network."""
from collections import Counter
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import uuid

import clinical_intelligence
import decision_hub as hub
import integration_research
import publication_evidence_runtime as publication
import query_engine
import store
from quality_check import digest
from test_publication_evidence_runtime import xml
import test_publication_ordinary_hooks as ordinary
from test_publication_ordinary_hooks import controlled_lookup,controlled_retrieval
from test_publication_reported_observations import METHODS,RESULTS

RECEIPTS=[]


class Observer:
    methods={
        ("publication_reported_observations.py","extract_reported_observations"),
        ("publication_evidence_runtime.py","extract_publications"),
        ("publication_evidence_runtime.py","attach_publications"),
        ("clinical_intelligence.py","_compute_observations"),
        ("clinical_intelligence.py","_dispatch"),
        ("decision_hub.py","make"),("unified_decision.py","finalize_card"),
    }
    names={f for _,f in methods}
    def __init__(self):self.calls=Counter();self.returns=Counter()
    def trace(self,frame,event,value):
        if event not in {"call","return"} or frame.f_code.co_name not in self.names:return
        key=(frame.f_code.co_filename.rsplit("/",1)[-1],frame.f_code.co_name)
        if key in self.methods:
            (self.calls if event=="call" else self.returns)[":".join(key)]+=1
    def __enter__(self):
        self.previous=sys.getprofile();self.thread_previous=threading.getprofile();threading.setprofile_all_threads(self.trace);sys.setprofile(self.trace);return self
    def __exit__(self,*exc):
        threading.setprofile_all_threads(self.thread_previous);sys.setprofile(self.previous)


class ReportedOrdinaryHooks(unittest.TestCase):
    setUp=ordinary.PublicationOrdinaryHooks.setUp
    tearDown=ordinary.PublicationOrdinaryHooks.tearDown

    def execute(self,legacy=False):
        question="Olaparib при раке яичников по состоянию на 31.12.2012"
        item={"id":uuid.uuid4().hex,"question":question,"speed":"fast",
              "created":"2026-12-04T20:00:00Z","as_of":"2026-12-04","state":"start"}
        body=xml(title="Olaparib in ovarian cancer",methods="Patients with ovarian cancer received olaparib or placebo. "+METHODS.replace("Examplemab","Olaparib"),
                 results=RESULTS.replace("Examplemab","Olaparib"))
        acquisitions=[]
        def ncbi(service,params,**kwargs):
            acquisitions.append({"service":service,"ids":params["id"],"bytes":len(body)})
            return body
        def synchronous_worker(record,*args,**kwargs):
            hub._run15(record)
            return hub.readpath(hub.ledger(record["id"])/"status.json")
        real_extract=publication.extract_publications
        def legacy_extract(*args,**kwargs):
            kwargs["observation_policy"]=publication.LEGACY_OBSERVATION_POLICY
            return real_extract(*args,**kwargs)
        with ExitStack() as stack:
            stack.enter_context(patch.object(store,"asset_list",return_value=[]))
            stack.enter_context(patch.object(query_engine,"lookup",side_effect=controlled_lookup))
            stack.enter_context(patch.object(integration_research,"enrich_query",side_effect=controlled_retrieval))
            stack.enter_context(patch("quality_literature._ncbi",side_effect=ncbi))
            stack.enter_context(patch("fast_gate.screen",return_value=dict(deep=False,audit=False,
                reason="engineering offline source budget",code="wait")))
            stack.enter_context(patch.object(hub,"ensure",side_effect=synchronous_worker))
            stack.enter_context(patch.dict(os.environ,{"RADAR_RESEARCH_NETWORK":"1","RADAR_SEMANTIC_MODELS":"0"}))
            if legacy:stack.enter_context(patch.object(publication,"extract_publications",side_effect=legacy_extract))
            with Observer() as seen:
                query_engine.research(item)
        self.assertEqual(item["state"],"done",item.get("summary"))
        state=hub.readpath(hub.ledger(item["id"])/"status.json")
        self.assertEqual(state["state"],"done",state.get("failures"))
        self.assertEqual(state["done"],1)
        result=hub.readpath(hub.ledger(item["id"])/(state["rows"][0]["key"]+".json"))
        self.assertTrue(publication.verify_attached(result)["valid"])
        self.assertEqual(result["clinical_intelligence"]["calculations"],[])
        self.assertFalse(result["unified_decision"]["recommendation"]["implementation_allowed"])
        nodes={n["id"]:n["hash"] for n in result["research_trace"]["nodes"]}
        self.assertEqual(nodes["publication_evidence"],digest(result["publication_evidence"]))
        self.assertEqual(hub.trace(result),result["trace"])
        parser_calls=seen.calls["publication_reported_observations.py:extract_reported_observations"]
        if legacy:
            self.assertEqual(parser_calls,0)
            self.assertEqual(result["clinical_intelligence"]["claims"],[])
        else:
            self.assertGreater(parser_calls,0)
            self.assertEqual(len(result["clinical_intelligence"]["claims"]),6)
            self.assertTrue(all(c["kind"] in {"published_endpoint","study_population"} for c in result["clinical_intelligence"]["claims"]))
            self.assertTrue(all(a["reported_projection_receipt"]["calculations_performed"]==0 for a in result["publication_evidence"]["accepted"]))
        for key in ["decision_hub.py:make","publication_evidence_runtime.py:attach_publications",
                    "unified_decision.py:finalize_card"]:
            self.assertGreater(seen.calls[key],0,key)
        self.assertGreater(seen.calls["clinical_intelligence.py:_compute_observations"],0) if not legacy else self.assertEqual(seen.calls["clinical_intelligence.py:_compute_observations"],0)
        self.assertEqual(seen.calls["clinical_intelligence.py:_dispatch"],0)
        RECEIPTS.append({"mode":"legacy_parser_control" if legacy else "ordinary_reported_projection",
            "source":"manufactured_engineering_HTTP_response","actual_network_calls":0,"model_calls":0,
            "acquisitions":acquisitions,"claims":len(result["clinical_intelligence"]["claims"]),
            "calculated_effects":len(result["clinical_intelligence"]["calculations"]),
            "observed_calls":dict(seen.calls),"observed_returns":dict(seen.returns),
            "publication_trace_bound":True,"clinical_benefit_established":False,
            "implementation_allowed":False,"interpretation_hash":item["semantic_query"]["interpretation_hash"]})
        return result

    def test_normal_request_reaches_real_projection_attachment_finalizer(self):
        self.execute()

    def test_same_normal_request_with_legacy_policy_does_not_invent_new_claims(self):
        self.execute(legacy=True)

    @classmethod
    def tearDownClass(cls):
        target=os.environ.get("RADAR_REPORTED_OBSERVER_OUT")
        if target:
            Path(target).write_text(json.dumps({"schema":"reported-projection-hook-proof/1",
                "engineering_only":True,"network_calls":0,"model_calls":0,"records":RECEIPTS},ensure_ascii=False,indent=2))


if __name__=="__main__":unittest.main()
