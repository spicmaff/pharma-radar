"""Synthetic ordinary-boundary checks, not measured historical accuracy."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import historical_forecast_runtime as r


def query():
    packet=json.loads((Path(__file__).parent/'docs/historical_forecast_sample_packet.json').read_text())
    return {'question':'Example Pharma AX-1 for demo disease', 'semantic_query':{
        'status':'admitted','interpretation_hash':'synthetic-only-hash','as_of':packet['cutoff'],
        'retrieval':{'products':['AX-1'],'conditions':['demo disease'],'end':packet['cutoff']}},
        'forecast_request':packet}


def card(q):
    return {'key':'engineering-asset','name':'AX-1','evidence':{'as_of':q['semantic_query']['retrieval']['end']},
            'research_scope':{'query':deepcopy(q)}}


class ForecastOrdinaryBoundary(unittest.TestCase):
    def test_valid_plan_runs_real_predictor_on_exact_subject(self):
        out=r.enrich_query(query())
        self.assertEqual(out['decision_forecast']['corporate_prediction']['action'],'advance')
        self.assertIsNone(out['decision_forecast']['corporate_prediction']['probability'])

    def test_plain_query_returns_a_real_structured_abstention(self):
        q=query();q.pop('forecast_request');out=r.enrich_query(q)
        forecast=out['decision_forecast']
        self.assertIsNone(forecast['corporate_prediction']['action'])
        self.assertIn('explicit_corporate_target_and_dated_evidence_not_supplied',forecast['ordinary_binding']['input_rejections'])
        self.assertTrue(forecast['generated_at'])

    def test_future_cutoff_request_is_not_forwarded(self):
        q=query();q['forecast_request']['cutoff']='2002-12-31';out=r.enrich_query(q)
        self.assertIsNone(out['decision_forecast']['corporate_prediction']['action'])
        self.assertIn('forecast_cutoff_differs_from_user_query',out['decision_forecast']['ordinary_binding']['input_rejections'])

    def test_unadmitted_query_never_issues_prediction(self):
        q=query();q['semantic_query']['status']='needs_clarification';out=r.enrich_query(q)
        self.assertIsNone(out['decision_forecast']['corporate_prediction']['action'])

    def test_another_asset_or_indication_cannot_receive_forecast(self):
        for field,value in [('products',['AX-10']),('conditions',['other disease'])]:
            q=query();q['semantic_query']['retrieval'][field]=value
            self.assertIsNone(r.enrich_query(q)['decision_forecast']['corporate_prediction']['action'])

    def test_revalidated_query_keeps_true_first_timestamp(self):
        a=r.enrich_query(query());b=r.enrich_query(a)
        self.assertEqual(a['decision_forecast'],b['decision_forecast'])

    def test_card_source_replay_and_tamper(self):
        q=query();out=r.attach_card(card(q),q)
        self.assertTrue(r.verify_card(out)['valid'])
        out['decision_forecast']['corporate_prediction']['action']='stop'
        self.assertFalse(r.verify_card(out)['valid'])

    def test_stripped_inputs_or_changed_scope_rejected(self):
        q=query();out=r.attach_card(card(q),q);out.pop('decision_forecast_inputs')
        self.assertFalse(r.verify_card(out)['valid'])
        out=r.attach_card(card(q),q);out['research_scope']['query']['semantic_query']['retrieval']['end']='2001-01-01'
        self.assertFalse(r.verify_card(out)['valid'])

    def test_card_date_and_exact_asset_hold(self):
        q=query()
        for field,value in [('name','AX-10'),('evidence',{'as_of':'1999-12-31'})]:
            c=card(q);c[field]=value
            out=r.attach_card(c,q)
            self.assertIsNone(out['decision_forecast']['corporate_prediction']['action'])

    def test_backdated_execution_rejected(self):
        q=query();out=r.attach_card(card(q),q);out['decision_forecast']['generated_at']='2001-12-01T00:00:00Z'
        self.assertFalse(r.verify_card(out)['valid'])

    def test_current_day_plain_query_is_valid_in_user_timezone(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        today=datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()
        q=query();q.pop('forecast_request')
        q['semantic_query']['as_of']=today;q['semantic_query']['retrieval']['end']=today
        out=r.attach_card(card(q),q)
        self.assertTrue(r.verify_card(out)['valid'],r.verify_card(out))

    def test_forecast_cannot_predate_actual_source_capture(self):
        q=query();out=r.attach_card(card(q),q)
        out['decision_forecast']['generated_at']='2020-01-01T00:00:00Z'
        self.assertFalse(r.verify_card(out)['valid'])

    def test_early_archive_replays_only_unchanged_no_request_abstentions(self):
        import historical_forecast
        q=query(); q.pop("forecast_request")
        compiled=q["semantic_query"]
        packet={"schema_version":"historical-forecast-packet-v1","mode":"retrospective_reconstruction",
                "cutoff":compiled["as_of"],"target":{},"sources":[],"evidence":[]}
        old=historical_forecast.predict(packet)
        old["ordinary_binding"]={"schema":"ordinary-decision-forecast-binding/1",
            "interpretation_hash":compiled["interpretation_hash"],"question_sha256":r._digest(q["question"]),
            "cutoff":compiled["as_of"],"request_supplied":False,"request_sha256":r._digest(None),
            "input_rejections":["explicit_corporate_target_and_dated_evidence_not_supplied"],
            "uses_triage_as_prediction":False,"uses_clinical_effect_as_company_action":False}
        q["decision_forecast"]=deepcopy(old)
        self.assertTrue(r.verify_query(q)["valid"])
        saved=card(q)
        old["ordinary_binding"]["dossier_key"]=saved["key"]
        saved.update(decision_forecast=old,decision_forecast_inputs={k:q[k] for k in ("question","semantic_query")})
        self.assertTrue(r.verify_card(saved)["valid"])
        for name,field,value in (("corporate_prediction","action","advance"),
                                 ("ordinary_binding","cutoff","1999-01-01"),
                                 ("scenario_sensitivity","scenarios",[{"action":"advance"}])):
            altered=deepcopy(saved); altered["decision_forecast"][name][field]=value
            self.assertFalse(r.verify_card(altered)["valid"])
        changed=deepcopy(saved); changed["research_scope"]["query"]["forecast_request"]=query()["forecast_request"]
        self.assertFalse(r.verify_card(changed)["valid"])
        changed=deepcopy(saved); changed["decision_forecast"]["generated_at"]="1990-01-01T00:00:00Z"
        self.assertFalse(r.verify_card(changed)["valid"])

    def test_first_person_filing_passage_is_review_only_and_immutable(self):
        import historical_forecast as hf
        q = query()
        packet = q["forecast_request"]
        packet["evidence"] = []
        text = "Regulatory filing update for AX-1.\n\nWe plan to submit in the US during the first half of 2002."
        source = packet["sources"][0]
        source.update(text=text, sha256=hf.sha256_text(text))
        q["semantic_query"]["analysis"] = {"obligations":[{"kind":"commercial_assumptions"}]}
        out = r.enrich_query(q)
        review = out["forecast_document_review"]
        self.assertFalse(review["admitted_evidence"])
        self.assertFalse(review["target_attribution_verified"])
        passage = review["passages"][0]
        quote = passage["quote"]
        self.assertEqual(quote["text"], text[quote["start"]:quote["end"]])
        self.assertEqual(passage["window_mentioned"], ["2002-01-01","2002-06-30"])
        self.assertIsNone(out["decision_forecast"]["corporate_prediction"]["action"])
        self.assertEqual(out["decision_forecast"]["supporting_sources"], [])
        self.assertTrue(r.verify_query(out)["valid"])
        quote["text"]="forged corporate announcement"
        self.assertFalse(r.verify_query(out)["valid"])
        for bad in ("future", "hash", "cutoff", "out_of_window", "deny", "tax", "different_asset","wrong_scope","no_asset","embedded_denial"):
            a = deepcopy(q)
            src = a["forecast_request"]["sources"][0]
            if bad == "future": src["available_at"] = "2002-05-01"
            elif bad == "hash": src["sha256"]="0"*64
            elif bad == "cutoff": a["forecast_request"]["cutoff"]="2001-11-01"
            elif bad == "different_asset": a["semantic_query"]["retrieval"]["products"]=["AX-11"]
            elif bad == "wrong_scope": a["forecast_request"]["target"]["action_scope"]="licensing"
            else:
                src["text"] = text.replace("2002","2032") if bad=="out_of_window" else (
                    text.replace("We plan","We do not plan") if bad=="deny" else
                    text.replace("AX-1","AX-10") if bad=="no_asset" else
                    text.replace("We plan","It is false that we plan") if bad=="embedded_denial" else
                    text.replace("submit in","submit tax returns in"))
                src["sha256"]=hf.sha256_text(src["text"])
            with self.subTest(bad=bad):
                self.assertNotIn("forecast_document_review",r.enrich_query(a))

    def test_readonly_inputs(self):
        q=query();before=deepcopy(q);r.enrich_query(q);self.assertEqual(q,before)


if __name__=='__main__':unittest.main()
