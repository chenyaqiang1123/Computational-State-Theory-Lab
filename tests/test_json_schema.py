import copy, json, pathlib, unittest
from jsonschema import Draft202012Validator, FormatChecker
from tests.test_contracts_strict import base
ROOT=pathlib.Path(__file__).resolve().parents[1]
SCHEMA=json.loads((ROOT/"schemas/state-descriptor-v0.1.schema.json").read_text())
VALIDATOR=Draft202012Validator(SCHEMA,format_checker=FormatChecker())

class JsonSchemaTests(unittest.TestCase):
    def test_all_recovery_classes(self):
        for cls in ("RECOMPUTABLE","RESTORABLE","APPROXIMATE","IRREPLACEABLE","EXTERNAL_EFFECT"):
            with self.subTest(cls=cls):
                self.assertEqual(list(VALIDATOR.iter_errors(base(cls))),[])
    def test_missing_conditional_contract_rejected(self):
        for cls,field in (("RECOMPUTABLE","reconstruction"),("APPROXIMATE","quality"),("IRREPLACEABLE","durability"),("EXTERNAL_EFFECT","external_effect")):
            with self.subTest(cls=cls):
                d=base(cls); del d[field]
                self.assertTrue(list(VALIDATOR.iter_errors(d)))
    def test_unknown_fields_rejected(self):
        d=base(); d["unreviewed"]=True
        self.assertTrue(list(VALIDATOR.iter_errors(d)))
    def test_bad_timestamp_rejected(self):
        d=base(); d["created_at"]="not-a-date"
        self.assertTrue(list(VALIDATOR.iter_errors(d)))
