import io,unittest,zipfile
from unittest.mock import patch
import decision_industry as d

class TestIndustry(unittest.TestCase):
    def setUp(self):
        d._cache.clear()
        self.addCleanup(d._cache.clear)
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as z:
            z.writestr('Applications.txt','ApplNo\tApplType\tSponsorName\n000001\tNDA\tExample\n000002\tBLA\tB\n000003\tANDA\tC\n')
            z.writestr('Submissions.txt','ApplNo\tSubmissionType\tSubmissionStatus\tSubmissionStatusDate\n000001\tSUPPL\tAP\t2020-01-01\n000001\tORIG\tAP\t2021-01-01\n000002\tORIG\tAP\t2021-01-01\n000003\tORIG\tTA\t2019-01-01\n')
            z.writestr('Products.txt','ApplNo\tProductNo\tDrugName\tActiveIngredient\tForm\n000001\t001\tAlpha\tABC\tTABLET\n000002\t001\tBeta\tBCD\tOTHER\n000003\t001\tGamma\tABC\tOTHER\n')
            z.writestr('patent.txt','Appl_Type~Appl_No~Product_No~Patent_No~Delist_Flag~Submission_Date~Patent_Expire_Date_Text\nN~000001~001~1~~Jan 1, 2021~Jan 1, 2030\nN~000001~001~1~~Jan 1, 2021~Jan 1, 2030\nN~000001~001~2~~Jan 1, 2023~Jan 1, 2030\nN~000001~001~3~Y~Jan 1, 2021~Jan 1, 2030\nN~000001~002~4~~Jan 1, 2021~Jan 1, 2030\n')
        raw=data.getvalue()
        for obj,k,val in ((d.q,'_fetch',(raw,None)),(d,'_orange',(d._patents(raw),None))):
            p=patch.object(obj,k,return_value=val)
            p.start()
            self.addCleanup(p.stop)
    def run_case(self,name='ABC',end='2021-01-01'):
        return d.analyze(name,'molecule',['A'],['Alpha',{'name':'Beta'},'Beta','Unknown'],end)
    def test_dates_and_links(self):
        x=self.run_case()
        self.assertEqual(x['regulatory']['metrics']['fda_matches'],1)
        self.assertEqual(x['rights']['metrics']['us_patents'],['1'])
        self.assertIsNone(x['rights']['metrics']['rf_fto'])
        self.assertIsNone(x['production']['metrics']['site_confirmed'])
        self.assertEqual(x['competition']['metrics']['peer_count'],2)
        self.assertEqual(x['competition']['metrics']['peers_with_fda'],1)
        self.assertTrue(x['regulatory']['sources'][1]['url'].endswith('000001'))
        self.assertEqual(self.run_case('abc','2020-12-31')['regulatory']['metrics']['fda_matches'],0)
        self.assertEqual(self.run_case('AB')['regulatory']['metrics']['fda_matches'],0)
        self.assertEqual(d.q._fetch.call_count,1)
    def test_bla(self):
        self.assertIsNone(self.run_case('Beta')['rights']['metrics']['us_patent_count'])
        d._orange.assert_not_called()
    def test_outage(self):
        d.q._fetch.side_effect=OSError()
        x=self.run_case()
        self.assertIsNone(x['regulatory']['metrics']['fda_matches'])
        self.assertIsNone(x['competition']['metrics']['peers_with_fda'])
        self.assertIsNone(x['rights']['metrics']['us_patent_count'])
    def test_secondary_outage(self):
        d._orange.side_effect=ValueError()
        result=self.run_case()
        self.assertEqual(result['regulatory']['metrics']['fda_matches'],1)
        self.assertIsNone(result['rights']['metrics']['us_patent_count'])
