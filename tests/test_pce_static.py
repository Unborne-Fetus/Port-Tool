import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from porttool.pce_static import _verified_inputs, _verify_receipt


class PceStaticTests(unittest.TestCase):
    def test_hash_and_reviewed_ranges(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); rom=root/"card.pce"; seeds=root/"seeds.json"
            raw=bytes(8192);digest=hashlib.sha256(raw).hexdigest();rom.write_bytes(raw)
            seed={"format":"pce-declared-roots-1","execution_evidence":False,
                  "image":{"sha256":digest,"profile":"base","header":"none","encoding":"linear"}}
            seeds.write_text(json.dumps(seed),encoding="utf-8")
            self.assertEqual(json.loads(_verified_inputs(rom,digest,seeds,[(0,4)],100)),seed)
            with self.assertRaisesRegex(ValueError,"bounded reviewed"):
                _verified_inputs(rom,digest,seeds,[(8190,4)],100)
            rom.write_bytes(bytes([1])*8192)
            with self.assertRaisesRegex(ValueError,"does not match"):
                _verified_inputs(rom,digest,seeds,[(0,4)],100)

    def test_receipt_requires_native_work_and_no_fallback(self):
        r={"qualified":True,"exit_code":0,"timed_out":False,
           "tool_source_unchanged":True,"build_outputs_unchanged":True,"input_hashes_unchanged":{"cartridge":True,"module_source":True},
           "work":{"native":100,"total":100,"interpreted":0},"result":{"guard_misses":0}}
        self.assertEqual(_verify_receipt(r),100)
        for changed in (dict(r,work={"native":0,"total":0,"interpreted":0}),
                        dict(r,result={"guard_misses":1}),
                        dict(r,work={"native":100,"total":101,"interpreted":1}),
                        dict(r,input_hashes_unchanged={"cartridge":True,"module_source":False}),
                        dict(r,timed_out=True)):
            with self.assertRaisesRegex(ValueError,"Native-only proof failed"):
                _verify_receipt(changed)
