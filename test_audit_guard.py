import json
import unittest
from audit_guard import validate_review

class AuditGuardTests(unittest.TestCase):
    def test_fabricated_quote_rejected(self):
        raw=json.dumps({'issues':[{'quote':'Simple free cash flow is operating cash flow minus capex.','category':'possible error','reason':'Missing citation'}]})
        report,ok=validate_review(raw,'Smucker demand may exceed production capacity.')
        self.assertFalse(ok)
        self.assertIn('Rejected 1 issue',report)
    def test_genuine_quote_retained_as_hypothesis(self):
        draft='Smucker demand may exceed production capacity.'
        raw=json.dumps({'issues':[{'quote':draft,'category':'missing evidence','reason':'Find a direct source.'}]})
        report,ok=validate_review(raw,draft)
        self.assertTrue(ok)
        self.assertIn('hypotheses',report)
        self.assertIn(draft,report)
    def test_empty_review_does_not_certify_accuracy(self):
        report,ok=validate_review('{"issues":[]}','An unsupported claim.')
        self.assertTrue(ok)
        self.assertIn('does not establish',report)
    def test_invalid_json_rejected(self):
        self.assertFalse(validate_review('not json','draft')[1])
if __name__=='__main__':
    unittest.main()
