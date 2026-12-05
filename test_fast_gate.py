import unittest
from fast_gate import screen
class Fast(unittest.TestCase):
 def gate(self,rr=['EXPERIMENTAL'],status=['COMPLETED'],event='trial_update',primary=[]):
    return screen('x',[dict(event=event)],dict(enumerate(rr)),[dict(status_trial=s,primary=primary) for s in status])
 def test_reg(self):self.assertTrue(self.gate(event='regulatory')['deep'])
 def test_data(self):self.assertTrue(self.gate(primary=[1])['deep'])
 def test_stop(self):self.assertEqual(self.gate(status=['WITHDRAWN'])['code'],'stop')
 def test_counter(self):self.assertTrue(self.gate(status=['WITHDRAWN','ACTIVE'])['deep'])
 def test_mixed(self):self.assertTrue(self.gate(['EXPERIMENTAL','ACTIVE_COMPARATOR'])['deep'])
 def test_watch(self):self.assertEqual(self.gate()['code'],'wait')
 def test_missing(self):self.assertTrue(self.gate(status=[None])['deep'])
 def test_sentinel(self):
    x=[screen(str(i),[{}],{'a':'unknown'},[dict(status_trial='ACTIVE')]) for i in range(1000)]
    self.assertTrue(0<sum(g['audit'] for g in x)<100)
    self.assertTrue(all(g['audit']==g['deep'] for g in x))
 def test_alias_safeguard(self):
    from decision_integrity import reconcile
    from unittest.mock import patch
    def run(name):
        a=dict(name=name,industry={'regulatory':{'metrics':{'fda_matches':2},'review':''}},papers={'papers':[]},checks=[],clinical=[],inputs=[{'event':'trial_update'}],triage={'study':'','bucket':'license','why':''})
        with patch('decision_hub.trace',return_value={}):return reconcile(a)['triage']['bucket']
    self.assertEqual(run('Pembrolizumab 200 mg'),'review')
    self.assertEqual(run('Pembrolizumab'),'license')
 def test_skip_io(self):
    from unittest.mock import patch
    from decision_hub import make
    import decision_industry
    with patch('decision_hub.cached') as papers,patch.object(decision_industry,'analyze') as sector:
        p=make(dict(name='Example',kind='molecule',aliases=['Example'],indices=[0],key='x'),[dict(name='Example',event='trial_update',status='UNKNOWN')],{},'2026-01-01',dict(deep=False,audit=False,reason='test'))
        papers.assert_not_called();sector.assert_not_called()
        self.assertEqual(p['papers']['status'],'skipped')
        self.assertFalse(p['triage']['authorized'])
