"""Offline contract tests. All requests end at an in-memory mock transport."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import openai_api as api

MODEL = "gpt-fixture-0"
DUMMY = "fixture-only-authorization"
INPUT = [{"role":"user","content":"定位这段合成信号。"}]
TOOLS = [{"type":"function","name":"spectrum","description":"Analyze",
          "parameters":{"type":"object","properties":{},"required":[],
                        "additionalProperties":False},"strict":True}]
CALL = {"type":"function_call","call_id":"call_01","name":"spectrum",
        "arguments":"{}","status":"completed"}
TEXT = {"type":"message","role":"assistant","status":"completed",
        "content":[{"type":"output_text","text":"处理完成。"}]}


def sse(*events):
    return "".join("event: " + item["type"] + "\r\ndata: " +
                   json.dumps(item,ensure_ascii=False) + "\r\n\r\n"
                   for item in events)


def delta(text):
    return {"type":"response.output_text.delta","delta":text}


class Protocol(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(api,"_settings",("","")))
        api.configure(MODEL,DUMMY)
        self.calls=[]

    def mock(self, data, status=200):
        def receive(req):
            self.assertEqual(str(req.url),"https://api.openai.com/v1/responses")
            self.assertEqual(req.method,"POST")
            self.assertEqual(req.headers["Authorization"],"Bearer "+DUMMY)
            self.assertNotIn(DUMMY.encode(),req.content)
            body=json.loads(req.content)
            self.calls.append(body)
            self.assertEqual(body["model"],MODEL)
            self.assertIs(body["store"],False)
            self.assertEqual(body["max_output_tokens"],4096)
            self.assertNotIn("messages",body)
            self.assertNotIn("reasoning_effort",body)
            self.assertNotIn("previous_response_id",body)
            if isinstance(data,Exception):
                raise data
            if isinstance(data,dict):
                return httpx.Response(status,json=data)
            headers={"Content-Type":"text/event-stream"}
            if status==302:
                headers["Location"]="https://example.invalid/"
            return httpx.Response(status,content=data.encode(),headers=headers)
        return httpx.MockTransport(receive)

    def generate(self,data,effort="default",status=200):
        return "".join(api.complete(INPUT,effort,transport=self.mock(data,status)))

    def turn(self,data,**opts):
        return api.turn("测试工具。", INPUT, TOOLS,transport=self.mock(data),**opts)

    def test_explicit_configuration_and_reset(self):
        self.assertTrue(api.ready())
        self.assertEqual(api.model_id(),MODEL)
        api.configure("","")
        self.assertFalse(api.ready())
        self.assertEqual(api.model_id(),"")
        with self.assertRaises(api.Problem):
            self.generate("")
        with self.assertRaises(api.Problem):
            self.turn({})
        for model,key in [("","key-123456789"),("sk-ignored-fake",DUMMY),("other:sk-wrong",DUMMY),
                          ("unknown model",DUMMY),(MODEL,"tiny"),(MODEL,"a"*16+"\nx")]:
            with self.subTest(model=model), self.assertRaises(api.Problem):
                api.configure(model,key)
            self.assertFalse(api.ready())
        self.assertFalse(self.calls)

    def test_never_put_credentials_in_model_input(self):
        with self.assertRaises(api.Problem) as error:
            list(api.complete([{"role":"user","content":DUMMY}],transport=self.mock("")))
        self.assertNotIn(DUMMY,str(error.exception))
        self.assertEqual(self.calls,[])

    def test_turn_stateless_replay(self):
        reasoning={"type":"reasoning","id":"rs_01","summary":[],"encrypted_content":"opaque"}
        items=[reasoning,CALL]
        output=self.turn({"status":"completed","output":items})
        self.assertEqual(output,items)
        first=self.calls[0]
        self.assertEqual(first["tools"],TOOLS)
        self.assertEqual(first["instructions"],"测试工具。")
        self.assertEqual(first["input"],INPUT)
        self.assertIs(first["stream"],False)
        self.assertIs(first["parallel_tool_calls"],False)
        self.assertIn("reasoning.encrypted_content",first["include"])
        self.assertEqual(first["tool_choice"],"auto")
        self.assertNotIn("reasoning",first)
        followup=INPUT+output+[{"type":"function_call_output","call_id":CALL["call_id"],
                              "output":json.dumps({"peak":50})}]
        out=api.turn("给出总结。",followup,TOOLS,"low",last=True,
                     transport=self.mock({"status":"completed","output":[TEXT]}))
        self.assertEqual(out,[TEXT])
        self.assertEqual(self.calls[-1]["input"],followup)
        self.assertEqual(self.calls[-1]["reasoning"],{"effort":"low"})
        self.assertEqual(self.calls[-1]["tool_choice"],"none")
        self.assertEqual(len(self.calls),2)

    def test_incomplete_or_refused_tool_result(self):
        for data in [
            {"status":"failed","error":{"message":"private"},"output":[CALL]},
            {"status":"incomplete","output":[CALL]},
            {"status":"completed","output":[]},
            {"status":"completed","output":[None]},
            {"status":"completed","output":[{"type":"message","content":[
                {"type":"refusal","refusal":"private"}]},CALL]},
            {"status":"completed","output":[{**CALL,"status":"in_progress"}]},
            "bad-json",
        ]:
            with self.subTest(data=data), self.assertRaises(api.Problem) as error:
                self.turn(data)
            self.assertNotIn("private",str(error.exception))
        with self.assertRaises(api.Problem):
            self.turn({"status":"completed","output":[CALL]},last=True)

    def test_stream_only_exposes_visible_text(self):
        data=": ping\n\n"+sse(
            {"type":"response.created"},
            {"type":"response.reasoning_summary_text.delta","delta":"private"},
            delta("幅度"),delta("谱"),
            {"type":"response.output_text.done","text":"幅度谱"},
            {"type":"response.completed","response":{"status":"completed"}})
        for effort in api.EFFORT:
            with self.subTest(effort=effort):
                self.assertEqual(self.generate(data,effort),"幅度谱")
                req=self.calls[-1]
                self.assertIs(req["stream"],True)
                self.assertEqual(req["input"],INPUT)
                if effort=="default":
                    self.assertNotIn("reasoning",req)
                else:
                    self.assertEqual(req["reasoning"],{"effort":effort})

    def test_truncation_or_refusal_is_not_complete(self):
        for suffix in [
            "", "data: [DONE]\n\n", "data: invalid-json\n\n",
            sse({"type":"response.output_text.done"}),
            sse({"type":"error","message":"private"}),
            sse({"type":"response.incomplete"}),
            sse({"type":"response.refusal.delta","delta":"private"}),
            sse({"type":"response.failed"}),
            sse({"type":"response.completed","response":{"status":"failed"}})
        ]:
            with self.subTest(event=suffix):
                reply=api.complete(INPUT,transport=self.mock(sse(delta("部分"))+suffix))
                self.assertEqual(next(reply),"部分")
                with self.assertRaises(api.Problem) as error:
                    next(reply)
                self.assertNotIn("private",str(error.exception))
        with self.assertRaises(api.Problem):
            self.generate(sse({"type":"response.completed","response":{"status":"completed"}}))

    def test_error_no_leak_no_retry(self):
        for i,status in enumerate([302,400,401,403,404,422,429,500,503],1):
            with self.subTest(code=status), self.assertRaises(api.Problem) as error:
                self.generate("private "+DUMMY,status=status)
            self.assertEqual(len(self.calls),i)
            self.assertNotIn(DUMMY,str(error.exception))
            self.assertNotIn("private",str(error.exception))
            self.assertIn(str(status),str(error.exception))
        for err in [httpx.ReadTimeout("private"),httpx.ConnectError("private")]:
            previous=len(self.calls)
            with self.assertRaises(api.Problem) as error:
                self.turn(err)
            self.assertNotIn("private",str(error.exception))
            self.assertEqual(len(self.calls),previous+1)

    def test_invalid_effort_or_budget(self):
        with self.assertRaises(api.Problem):
            self.generate("",effort="made-up")
        for timeout in (0,-1,float("nan"),float("inf")):
            with self.assertRaises(api.Problem):
                self.turn({},timeout=timeout)
        self.assertFalse(self.calls)


if __name__=="__main__":
    unittest.main(verbosity=2)
