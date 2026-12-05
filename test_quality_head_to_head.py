"""Pairing, timed-pass and unit-provenance checks with explicitly synthetic receipts."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from checks.quality_pair_benchmark import prompt
from quality_head_to_head import build, compact_visible_json, fingerprint, FIXTURES, VOCAB_SHA


class QualityHeadToHeadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        packet = json.loads((FIXTURES/'quality_pair_tasks.json').read_text())
        packet['tasks'] = packet['tasks'][:2]
        self.put('tasks', packet)
        self.gold = json.loads((FIXTURES/'quality_pair_gold.json').read_text())
        self.put('gold', self.gold)
        self.tasks = {t['task_id']: t for t in packet['tasks']}
        self.prompts = {key: prompt(packet['instructions'], t) for key,t in self.tasks.items()}

    def put(self, label, value):
        (self.folder/f'quality_pair_{label}.json').write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')

    def row(self, key, seconds=2, bad_source=False, fenced=False):
        answers = {k:dict(value=v['value'],source=v['sources'][0]) for k,v in self.gold['records'][key].items()}
        if bad_source:
            answers[next(iter(answers))]['source'] = 'another.trial'
        raw = json.dumps(dict(task_id=key,answers=answers),ensure_ascii=False)
        if fenced:
            raw = '```json\n'+raw+'\n```'
        return dict(task_id=key,raw_answer=raw,prompt_sha256=fingerprint(self.prompts[key]),
                    answer_sha256=fingerprint(raw),captured_at='2026-12-04T09:00:00+00:00',
                    seconds=seconds,model_input=0,model_output=0)

    def capture(self, tag, records, **kwargs):
        self.put(tag, dict(profile='Synthetic unit test', timing_scope='Синтетический таймер.',records=records,**kwargs))

    def test_equal_factual_answers_with_fences_and_real_batch(self):
        radar = [self.row('T1',1),self.row('T2',3)]
        web = [self.row('T1',5, fenced=True),self.row('T2',7)]
        self.capture('radar',radar,batch_seconds=5,batch_scope='Полный проход теста.')
        self.capture('web',web)
        doc = build(self.folder)
        a,b,c = doc['results']
        self.assertIn('равны',doc['takeaways'][0])
        self.assertEqual((a['quality']['correct'],b['quality']['correct'],b['quality']['total']), (10,10,10))
        self.assertEqual((a['quality']['format_ok_tasks'],b['quality']['format_ok_tasks']), (2,1))
        self.assertEqual((a['timing']['total_s'],a['timing']['median_s']), (5,2))
        self.assertEqual(b['timing']['total_s'],12)
        self.assertEqual(b['timing']['total_kind'],'sum_request_intervals')
        self.assertIsNone(b['tokens']['model_total'])
        self.assertEqual(a['tokens']['model_total'],0)
        self.assertIsNone(c['quality']['correct'])
        json.dumps(doc,ensure_ascii=False,allow_nan=False)

    def test_partial_pairs_do_not_inherit_full_pass(self):
        self.capture('radar',[self.row('T1',1),self.row('T2',3)],batch_seconds=20)
        self.capture('web',[self.row('T2',9,bad_source=True)])
        doc = build(self.folder)
        a,b = doc['results'][:2]
        self.assertEqual((a['tasks_completed'],b['tasks_completed']), (2,1))
        self.assertEqual((a['quality']['total'],b['quality']['total']), (5,5))
        self.assertEqual((a['quality']['correct'],b['quality']['correct']), (5,4))
        self.assertEqual(a['timing']['total_s'],3)
        self.assertIsNone(a['timing']['batch_elapsed_s'])
        self.assertFalse(doc['pairs'][0]['paired'])

    def test_missing_time_keeps_quality_and_missing_capture_is_not_a_zero(self):
        self.capture('radar',[self.row('T1'),self.row('T2')])
        doc = build(self.folder)
        self.assertIsNone(doc['results'][0]['quality']['rate'])
        self.capture('web',[self.row('T1'),self.row('T2',None)])
        web = build(self.folder)['results'][1]
        self.assertEqual(web['quality']['rate'],1)
        self.assertIsNone(web['timing']['total_s'])
        self.assertEqual(web['timing']['n'],1)

    def test_duplicate_bad_hash_and_timestamp_fail_independently(self):
        self.capture('radar',[self.row('T1'),self.row('T2')])
        rows = [self.row('T1'),self.row('T1'),self.row('T2')]
        rows[-1]['raw_answer'] += ' changed'
        self.capture('web',rows)
        doc = build(self.folder)
        self.assertEqual(doc['results'][1]['status'],'invalid')
        self.assertEqual(doc['results'][1]['tasks_completed'],0)
        rows = [self.row('T1'),self.row('T2')]
        rows[1]['captured_at'] = 'yesterday'
        self.capture('web',rows)
        self.assertEqual(build(self.folder)['results'][1]['tasks_completed'],1)

    def test_development_and_prospective_control_are_not_pooled(self):
        self.capture('radar',[self.row('T1',bad_source=True), self.row('T2')])
        self.capture('web',[self.row('T1'), self.row('T2')])
        self.assertNotIn('iteration', build(self.folder))
        retest = self.folder/'quality_pair_retest'
        retest.mkdir()
        (retest/'quality_pair_radar.json').write_text(json.dumps({'records':[self.row('T1'),self.row('T2')]}))
        held = self.folder/'quality_pair_holdout'
        held.mkdir()
        cutoff = '2026-12-03T00:00:00Z'
        packet = json.loads((self.folder/'quality_pair_tasks.json').read_text())
        task = json.loads(json.dumps(packet['tasks'][0]))
        task['task_id'], task['study_id'] = 'H1', 'NCT12345678'
        task['record']['protocolSection']['identificationModule']['nctId'] = 'NCT12345678'
        packet.update(tasks=[task],frozen_utc=cutoff)
        text = json.dumps(packet)
        (self.folder/'quality_holdout_tasks.json').write_text(text)
        sent = prompt(packet['instructions'],task)
        gold = dict(records={'H1':self.gold['records']['T1']},frozen_utc=cutoff,
                    task_pack_sha256=fingerprint(text),prompt_sha256={'H1':fingerprint(sent)})
        (self.folder/'quality_holdout_gold.json').write_text(json.dumps(gold))
        context = self.row('T1')
        payload = json.loads(context['raw_answer'])
        payload['task_id'] = 'H1'
        raw = json.dumps(payload)
        context.update(task_id='H1',raw_answer=raw,prompt_sha256=fingerprint(sent),answer_sha256=fingerprint(raw))
        (held/'quality_pair_radar.json').write_text(json.dumps({'records':[context]}))
        (held/'quality_pair_web.json').write_text(json.dumps({'records':[context]}))
        doc = build(self.folder)
        groups = doc['iteration']['groups']
        self.assertEqual([g['id'] for g in groups],['retest','holdout'])
        self.assertEqual(doc['results'][0]['quality']['correct'],9)
        self.assertEqual([g['results'][0]['quality']['total'] for g in groups],[10,5])
        self.assertEqual(groups[0]['results'][0]['quality']['correct'],10)
        self.assertNotIn('results',doc['iteration'])
        context['captured_at'] = '2026-12-02T00:00:00Z'
        (held/'quality_pair_web.json').write_text(json.dumps({'records':[context]}))
        self.assertEqual([g['id'] for g in build(self.folder)['iteration']['groups']],['retest'])

    def test_repeat_verification_and_primary_interval(self):
        r1, r2 = self.row('T1',3), self.row('T2',4)
        self.capture('radar',[r1,r2])
        r1['timing_repeat'] = dict(seconds=3,captured_at='2026-12-04T10:00:00Z',raw_answer=r1['raw_answer'],
                                   answer_sha256=r1['answer_sha256'],primary_interval_s=[.5,12])
        self.capture('web',[r1,r2])
        info = build(self.folder)['results'][1]['timing']
        self.assertEqual(info['primary_sum_interval_s'], [4.5,16])
        self.assertEqual(info['timed_repeat_ids'], ['T1'])
        self.assertEqual(info['total_s'],7)
        r1['timing_repeat']['raw_answer'] += 'changed'
        self.capture('web',[r1,r2])
        doc = build(self.folder)
        self.assertIsNone(doc['results'][1]['timing']['total_s'])
        self.assertEqual(doc['results'][1]['quality']['correct'],10)

    def test_semantically_named_source_answers_reach_report(self):
        self.capture('radar',[self.row('T2')])
        row = self.row('T2')
        payload = json.loads(row['raw_answer'])
        answers = payload['answers']
        answers['scope'] = {'value': {'object':'regimen','groups':{
            'OG000':'Olaparib/Carboplatin AUC4/Paclitaxel','OG001':'Carboplatin AUC6/Paclitaxel'}},
            'source':'resultsSection.outcomeMeasuresModule.outcomeMeasures[0].groups'}
        answers['estimate']['value'] = {'estimate':0.51, 'lower':0.34, 'upper':0.77}
        answers['safety_test']['value'] = {'affected':17, 'at_risk':81}
        answers['safety_control']['value'] = {'affected':19, 'at_risk':75}
        row['raw_answer'] = json.dumps(payload)
        row['answer_sha256'] = fingerprint(row['raw_answer'])
        self.capture('web',[row])
        doc = build(self.folder)
        web = doc['results'][1]['quality']
        self.assertEqual((web['correct'],web['semantic_correct'],web['strict_correct']), (5,5,1))
        self.assertTrue(all(c['passed'] for c in doc['pairs'][1]['answers'][1]['checks']))
        answers['estimate']['value']['upper'] = 7.7
        row['raw_answer'] = json.dumps(payload)
        row['answer_sha256'] = fingerprint(row['raw_answer'])
        self.capture('web',[row])
        self.assertEqual(build(self.folder)['results'][1]['quality']['correct'],4)

    def test_uniform_json_counts_bind_to_exact_strings_and_group(self):
        raw = ' { "message" : "a b \\"x\\"", "number" : 1.000e0 } '
        self.assertEqual(compact_visible_json(raw), '{"message":"a b \\"x\\"","number":1.000e0}')
        self.assertIsNone(compact_visible_json('not JSON'))
        row = self.row('T1')
        self.capture('radar',[row])
        self.capture('web',[row])
        retest = self.folder/'quality_pair_retest'
        retest.mkdir()
        (retest/'quality_pair_radar.json').write_text(json.dumps({'records':[row]}))
        pack_sha = hashlib.sha256((self.folder/'quality_pair_tasks.json').read_bytes()).hexdigest()
        header = dict(task_pack_sha256=pack_sha,vocab_sha256=VOCAB_SHA,encoding='o200k_base')
        public = [dict(system=k,task_id='T1',prompt_sha256=row['prompt_sha256'],answer_sha256=row['answer_sha256'],
                       visible_input=82,visible_output=36) for k in ('radar','chatgpt')]
        compact = [dict(system=k,task_id='T1',raw_sha256=row['answer_sha256'],
                        compact_sha256=fingerprint(compact_visible_json(row['raw_answer'])),
                        supplied_tokens=36,compact_tokens=31) for k in ('radar','chatgpt')]
        def save(folder,name,rows):
            (folder/('quality_pair_'+name+'.json')).write_text(json.dumps(dict(header,records=rows)))
        for folder in (self.folder,retest):
            save(folder,'tokens',public)
            save(folder,'compact_tokens',compact)
        report = build(self.folder)
        self.assertNotIn('compact_visible_output',report['results'][0]['tokens'])
        group = report['iteration']['groups'][0]
        self.assertEqual([r['tokens']['compact_visible_output'] for r in group['results']],[31,31])
        self.assertTrue(any('едином компактном JSON' in line for line in group['limits']))
        for field in ('raw_sha256','compact_sha256','supplied_tokens'):
            corrupted = [dict(compact[0],**{field:0}),compact[1]]
            save(retest,'compact_tokens',corrupted)
            first, second = build(self.folder)['iteration']['groups'][0]['results']
            self.assertNotIn('compact_visible_output',first['tokens'])
            self.assertEqual(second['tokens']['compact_visible_output'],31)
            self.assertIsNone(second['tokens']['model_total'])

    def test_token_cache_bound_to_document_and_answer(self):
        row = self.row('T1')
        self.capture('radar',[row])
        self.capture('web',[row])
        packet = hashlib.sha256((self.folder/'quality_pair_tasks.json').read_bytes()).hexdigest()
        entries = [dict(system=k,task_id='T1',prompt_sha256=row['prompt_sha256'],answer_sha256=row['answer_sha256'],
                        visible_input=82,visible_output=36) for k in ('radar','chatgpt')]
        file = dict(task_pack_sha256=packet,vocab_sha256=VOCAB_SHA,encoding='o200k_base',records=entries)
        self.put('tokens',file)
        a,b = build(self.folder)['results'][:2]
        self.assertEqual([x['tokens']['visible_output'] for x in (a,b)],[36,36])
        entries[0]['answer_sha256'] = '0'*64
        self.put('tokens',file)
        a,b = build(self.folder)['results'][:2]
        self.assertIsNone(a['tokens']['visible_input'])
        self.assertEqual(b['tokens']['visible_input'],82)
        file['task_pack_sha256'] = '0'*64
        self.put('tokens',file)
        self.assertIsNone(build(self.folder)['results'][1]['tokens']['visible_input'])


if __name__ == '__main__':
    unittest.main()
