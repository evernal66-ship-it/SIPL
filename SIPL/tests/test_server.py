"""FastAPI integration with in-memory fixtures and simulated tool calls."""
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import Mock,patch
import uuid
from zipfile import ZipFile

from fastapi.testclient import TestClient
from fastapi import HTTPException
import httpx
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'lesson09'),str(ROOT)]
import learning
import openai_api as api
from speech import server
from speech.engine import DEMO_FILE, DEMO_REF


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        uri=f"file:signaldesk-{uuid.uuid4().hex}?mode=memory&cache=shared"
        def connect():
            db=sqlite3.connect(uri,uri=True)
            db.row_factory=sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            return db
        keeper=connect()
        cls.addClassCleanup(keeper.close)
        cls.enterClassContext(patch.object(learning,"connect",connect))
        cls.enterClassContext(patch.object(learning,"DB",Mock()))
        from app import app
        learning.init()
        if not getattr(app.state,"speech_mounted",False):
            server.mount(app)
            app.state.speech_mounted=True
        cls.client=cls.enterClassContext(TestClient(app,headers={"X-Classroom":"1"}))

    def setUp(self):
        self.enterContext(patch.object(api,"_settings",("","")))
        self.mock=self.enterContext(patch.object(api,"turn",side_effect=AssertionError("unexpected call")))

    def post_bytes(self,url,content=b"",**params):
        return self.client.post("/speech/"+url,params=params,content=content,
                                headers={"Content-Type":"application/octet-stream"})

    def run_demo(self,mode="compare"):
        result=self.post_bytes("run",demo=True,mode=mode)
        self.assertEqual(result.status_code,200)
        return result.json()["report"]

    def test_offline_guards(self):
        info=self.client.get("/speech/status").json()
        self.assertFalse(info["online"])
        self.assertFalse(info["model"])
        report=self.run_demo()
        request=dict(run_id=report["run_id"],question="复核",consent="send-using-openai-api")
        self.assertEqual(self.client.post("/speech/ask",json=request).status_code,409)
        api.configure("gpt-fixture","fixture-authorization")
        self.assertEqual(self.client.post("/speech/ask",json={**request,"consent":""}).status_code,409)
        self.assertEqual(self.client.post("/speech/ask",json={**request,"budget":1}).status_code,422)
        self.assertEqual(self.client.post("/speech/ask",json={**request,"run_id":"0"*32}).status_code,409)
        self.assertEqual(self.client.post("/speech/ask",json=request,headers={"X-Classroom":""}).status_code,403)
        self.mock.assert_not_called()

    def test_local_routes_no_extra_files_or_requests(self):
        for target in ("/","/guide","/classroom","/speech/status"):
            with self.subTest(target=target):
                response=self.client.get(target)
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.headers["cache-control"],"no-store")
                self.assertIn("content-security-policy",response.headers)
        api.configure("gpt-fixture","fixture-authorization")
        status=self.client.get("/speech/status")
        self.assertTrue(status.json()["online"])
        self.assertEqual(status.json()["model"],"gpt-fixture")
        self.assertNotIn("fixture-authorization",status.text)
        self.assertNotIn("fixture-authorization",self.client.get("/api/state").text)
        self.assertEqual(self.client.post("/speech/run?demo=true",json={}).status_code,415)
        with patch.object(server,"MAX_REQUEST",32):
            self.assertEqual(self.post_bytes("run",b"0"*33,wav_size=33).status_code,413)
        with learning.connect() as con:
            self.assertEqual(con.execute("PRAGMA database_list").fetchone()[2],"")
        self.mock.assert_not_called()

    def test_expired_evicted_and_forgotten_runs_do_not_fall_back(self):
        runs=server.CurrentRuns()
        active=[Mock(run_id=uuid.uuid4().hex) for _ in range(5)]
        with patch.object(server,"monotonic",return_value=12):
            for s in active:
                runs.put(s)
            with self.assertRaises(HTTPException) as old:
                runs.get(active[0].run_id)
            self.assertEqual(old.exception.status_code,409)
            self.assertIs(runs.get(active[1].run_id),active[1])
            runs.discard(active[1].run_id)
            with self.assertRaises(HTTPException):
                runs.get(active[1].run_id)
        with patch.object(server,"monotonic",return_value=1813):
            with self.assertRaises(HTTPException) as stale:
                runs.get(active[-1].run_id)
            self.assertEqual(stale.exception.status_code,409)
        self.mock.assert_not_called()

    def test_service_failure_is_recoverable_and_does_not_retry(self):
        api.configure("gpt-fixture","fixture-authorization")
        report=self.run_demo()
        payload=dict(run_id=report["run_id"],question="解释本次结果",consent="send-using-openai-api")
        self.mock.side_effect=api.Problem("模拟连接中断")
        for attempt in (1,2):
            response=self.client.post("/speech/ask",json=payload)
            self.assertEqual(response.status_code,409)
            self.assertIn("模拟连接中断",response.json()["detail"])
            self.assertEqual(self.mock.call_count,attempt)
        saved=self.client.post("/speech/export",json={"run_id":report["run_id"]})
        self.assertEqual(saved.status_code,200)
        with ZipFile(BytesIO(saved.content)) as z:
            self.assertEqual(json.loads(z.read("report.json")),report)

    def test_submission_and_stateless_replay(self):
        # Use only the same in-memory handler for every simulated response.
        api.configure("gpt-fixture","fixture-authorization")
        report=self.run_demo()
        calls=[]
        def handle(req):
            self.assertEqual(str(req.url),"https://api.openai.com/v1/responses")
            self.assertNotIn(report["run_id"].encode(),req.content)
            self.assertNotIn(report["input_sha256"].encode(),req.content)
            self.assertNotIn(b"fixture-authorization",req.content)
            body=json.loads(req.content)
            calls.append(body)
            self.assertEqual(body["reasoning"],{"effort":"medium"})
            if len(calls)==1:
                self.assertEqual(body["tool_choice"],"auto")
                out=[dict(type="function_call",name="evaluate_events",arguments="{}",call_id="c01")]
            else:
                self.assertEqual(body["tool_choice"],"none")
                item=body["input"][-1]
                self.assertEqual(item["type"],"function_call_output")
                self.assertEqual(item["call_id"],"c01")
                score=json.loads(item["output"])["node2"]["score"]
                self.assertAlmostEqual(score,report["node2"]["score"],places=6)
                out=[dict(type="message",role="assistant",content=[dict(type="output_text",text="模拟解释")])]
            return httpx.Response(200,json=dict(status="completed",output=out))
        def mock(*args,**kw):
            kw["transport"]=httpx.MockTransport(handle)
            return original_turn(*args,**kw)
        self.mock.side_effect=mock
        payload=dict(run_id=report["run_id"],question="解释结果",consent="send-using-openai-api",
                     budget=2,effort="medium")
        result=self.client.post("/speech/ask",json=payload)
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()["text"],"模拟解释")
        self.assertEqual(len(calls),2)
        self.assertNotIn("fixture-authorization",result.text)

    def test_local_export_verify_and_forget(self):
        report=self.run_demo()
        run={"run_id":report["run_id"]}
        archive=self.client.post("/speech/export",json=run)
        self.assertEqual(archive.status_code,200)
        with ZipFile(BytesIO(archive.content)) as z:
            self.assertEqual(json.loads(z.read("report.json")),report)
            self.assertNotIn("demo_ref.npz",z.namelist())
            with np.load(BytesIO(z.read("stage3_result.npz")),allow_pickle=False) as data:
                self.assertEqual(data["run_id"].item(),report["run_id"])
                self.assertEqual(int(data["active_mask"].sum()),report["node2"]["predicted"])
        status=self.post_bytes("verify",archive.content,demo=True)
        self.assertEqual(status.status_code,200)
        self.assertTrue(status.json()["verified"])
        self.assertEqual(status.json()["node2"],report["node2"])
        self.assertEqual(self.client.post("/speech/forget",json=run).status_code,200)
        self.assertEqual(self.client.post("/speech/export",json=run).status_code,409)
        self.assertEqual(self.post_bytes("verify",archive.content[:150],demo=True).status_code,400)
        self.mock.assert_not_called()

    def test_user_bytes(self):
        wav,ref=DEMO_FILE.read_bytes(),DEMO_REF.read_bytes()
        report=self.post_bytes("run",wav+ref,wav_size=len(wav),ref_size=len(ref),
                               threshold=0.02).json()["report"]
        self.assertTrue(report["node2"]["passed"])
        no_ref=self.post_bytes("run",wav,wav_size=len(wav)).json()["report"]
        self.assertIsNone(no_ref["node1"])
        self.assertIsNone(no_ref["node2"])
        self.assertTrue(no_ref["issue"])
        self.assertEqual(self.post_bytes("run",wav,demo=True,wav_size=len(wav)).status_code,400)
        self.assertEqual(self.post_bytes("run",wav,wav_size=100).status_code,400)
        self.assertEqual(self.post_bytes("run",wav,wav_size=len(wav),q=0).status_code,400)
        for raw in (b"",b"invalid"):
            self.assertEqual(self.post_bytes("run",raw,wav_size=len(raw)).status_code,400)
        invalid=self.post_bytes("run",wav+b"invalid",wav_size=len(wav),ref_size=7)
        self.assertEqual(invalid.status_code,200)
        self.assertIsNone(invalid.json()["report"]["node2"])
        self.assertTrue(invalid.json()["report"]["issue"])
        self.mock.assert_not_called()

    def test_export_uses_requested_run_not_latest_one(self):
        first=self.run_demo(mode="fixed")
        second=self.run_demo(mode="compare")
        self.assertNotEqual(first["run_id"],second["run_id"])
        self.assertNotEqual(first["threshold"],second["threshold"])
        for report in (first,second):
            raw=self.client.post("/speech/export",json={"run_id":report["run_id"]})
            self.assertEqual(raw.status_code,200)
            verified=self.post_bytes("verify",raw.content,demo=True)
            self.assertEqual(verified.status_code,200)
            self.assertEqual(verified.json()["run_id"],report["run_id"])
            self.assertEqual(verified.json()["threshold"],report["threshold"])
            self.assertEqual(verified.json()["node2"],report["node2"])
        self.mock.assert_not_called()


original_turn=api.turn
if __name__=="__main__":
    unittest.main(verbosity=2)
