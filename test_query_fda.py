import unittest, io, zipfile
from unittest.mock import patch
import query_fda as f
class FDAQueryTests(unittest.TestCase):
 def test_first_inclusive(self):
  data=io.BytesIO()
  with zipfile.ZipFile(data,'w') as z:
   z.writestr('SubmissionClass_Lookup.txt','SubmissionClassCodeID\tSubmissionClassCode\n1\tTYPE 1\n2\tTYPE 10\n')
   z.writestr('Applications.txt','ApplNo\tApplType\tSponsorName\n000001\tNDA\tA\n000002\tBLA\tB\n000003\tNDA\tC\n000004\tANDA\tD\n000005\tNDA\tE\n000006\tNDA\tF\n')
   z.writestr('Products.txt','ApplNo\tDrugName\tActiveIngredient\n000001\tX\tXX\n000001\tX\tXX\n')
   z.writestr('Submissions.txt','ApplNo\tSubmissionClassCodeID\tSubmissionType\tSubmissionNo\tSubmissionStatus\tSubmissionStatusDate\n000001\t1\tORIG\t1\tAP\t2026-11-05\n000002\t1\tORIG\t1\tAP\t2026-12-04\n000003\t1\tSUPPL\t2\tAP\t2026-11-30\n000004\t1\tORIG\t1\tAP\t2026-11-30\n000005\t1\tORIG\t1\tTA\t2026-11-30\n000006\t2\tORIG\t1\tAP\t2026-11-25\n000006\t1\tORIG\t2\tAP\t2026-11-28\n')
  with patch.object(f,'_fetch',return_value=(data.getvalue(),'Fri, 04 Dec 2026 15:08:34 GMT')):
   result=f.fda('2026-11-05','2026-12-04')
   self.assertEqual(result['total'],3)
   self.assertEqual([x['kind'] for x in result['items']],['molecule','unknown','unknown'])
   self.assertEqual(result['items'][0]['name'],'XX')
   self.assertEqual(f.fda('2026-11-28','2026-12-03')['total'],0)
 def test_unavailable(self):
  with patch.object(f,'_fetch',return_value=(b'bad',None)):
   self.assertFalse(f.fda('2026-11-05','2026-12-04')['available'])
 def test_range(self):
  with self.assertRaises(ValueError):f.fda('2026-12-04','2026-11-05')
