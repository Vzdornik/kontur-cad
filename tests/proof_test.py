"""Negative proof cases only. The stand uses invented records and no CAD process."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"kit"/"tools"))
import joint_check
import proof_json
import reverse
import sheet
from stepdiff import Unverified


class Proofs(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name)/"proof.json"
        self.model = Path(work.name)/"model.m3d"
        self.model.write_bytes(b"fixture only")
        self.log = {
            "proof":dict(mcp="0.24.0",cad="24.0.0.0",rescued=0,owned=True,launched=True,released=True,exited=True),
            "pdf":dict(code=1,localViews=3,unchanged=True,files={}),
            "export":dict(unchanged=True)}
        self.files = {k:k.encode() for k in ("case.pdf","case.cdw","case.a3d","body.m3d","lid.m3d","case.dxf")}
        self.log["pdf"]["files"] = {k:sheet.digest(v) for k,v in self.files.items() if not k.endswith("dxf")}
        self.log["export"].update({ext:sheet.digest(self.files["case."+ext]) for ext in ("cdw","dxf")})

    def test_strict_json(self):
        for raw in ('null','{}','[]','false','true','0','""','{','{"a":NaN}','{"a":1e999}',
                    '{"a":{"flag":false,"flag":true}}'):
            with self.subTest(raw=raw),self.assertRaises(Unverified):
                self.path.write_text(raw,encoding="utf-8")
                proof_json.load_object(self.path)
        self.path.write_text('{"value":0}',encoding="utf-8-sig")
        self.assertEqual(proof_json.load_object(self.path),{"value":0})

    def test_manifest_option_cannot_disappear(self):
        args = argparse.Namespace(archive=None,bom=None,verify=self.model,plan=None,probe=None,
                                  manifest=self.path,replay=False,pdf_python=None)
        with patch.object(sheet,"verify_archive",return_value=({},{})) as verify:
            for raw in ('null','{"files":{},"files":{}}'):
                self.path.write_text(raw,encoding="utf-8")
                with self.assertRaises(Unverified):
                    sheet.execute(args)
            verify.assert_not_called()
            args.manifest=None
            self.assertEqual(sheet.execute(args)["trust"],"internal_consistency")
            self.assertIs(verify.call_args.args[2],proof_json.OMITTED)

    def test_explicit_none_and_bool_are_not_a_manifest(self):
        with patch.object(sheet,"unpack",return_value={"manifest.json":b'{"items":[{"n":1}]}'}):
            for bad in (None,False,{},{"items":[{"n":True}]}):
                with self.assertRaisesRegex(Unverified,"внешнего манифеста"):
                    sheet.verify_archive(b"",None,bad)

    def test_incomplete_reference_before_geometry(self):
        for bad in (None,{},False,{"status":"pass","card":{"n":True}},
                    {"status":"pass","card":{"n":1},"files":{},"assembly":{}}):
            with self.assertRaises(Unverified):
                joint_check.check(self.model.parent,{"n":1},bad)

    def test_native_types_and_binding(self):
        expected=hashlib.sha256(self.model.read_bytes()).hexdigest()
        valid=dict(solid=True,bodies=1,parameters={"x":12})
        def run(row,digest="step"):
            record=dict(reopened=row,files=dict(m3d=dict(sha256=expected),step=dict(sha256="step")))
            self.path.write_text(json.dumps(record),encoding="utf-8")
            return reverse.check_native(self.model,self.path,digest)
        self.assertEqual(run(valid)["sha256"],expected)
        with self.assertRaises(Unverified):
            run(valid,"different")
        for key,bad in (("solid",[False,1,"false","true",None]),("bodies",[True,False,1.0,0,2,"1",None])):
            for value in bad:
                with self.subTest(field=key,value=value),self.assertRaises(Unverified):
                    run({**valid,key:value})
            with self.assertRaises(Unverified):
                run({k:v for k,v in valid.items() if k!=key})

    def test_supported_mcp(self):
        for version in ("0.24.0", "0.25.0", "0.26.0", None):
            sample = deepcopy(self.log)
            sample["proof"]["mcp"] = version
            if version in ("0.24.0", "0.25.0"):
                sheet.check_sources(sample, self.files)
            else:
                with self.assertRaises(Unverified):
                    sheet.check_sources(sample, self.files)

    def test_session_and_transfer_types(self):
        sheet.check_sources(self.log,self.files)
        for group,key,values in [
            *(("proof",k,[False,1,None,"false","true"]) for k in ("owned","launched","exited","released")),
            ("proof","rescued",[False,0.0,None,"0",1]),("pdf","code",[True,1.0,"1"]),
            ("pdf","localViews",[3.0,"3"]),("pdf","unchanged",[1,"false",False]),
            ("export","unchanged",["false",1,False])]:
            for value in values:
                changed=deepcopy(self.log)
                changed[group][key]=value
                with self.subTest(group=group,key=key,value=value),self.assertRaises(Unverified):
                    sheet.check_sources(changed,self.files)
            changed=deepcopy(self.log)
            del changed[group][key]
            with self.assertRaises(Unverified):
                sheet.check_sources(changed,self.files)


if __name__=="__main__":
    unittest.main(verbosity=2)
