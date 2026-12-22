"""Offline exercise of actual local tools through a simulated Responses service."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import openai_api as api
from speech import agent, dsp
from speech.engine import DEMO_FILE, DEMO_REF, Options, Session


def call(name="evaluate_events", args="{}", marker="call_1"):
    return dict(type="function_call", name=name, arguments=args, call_id=marker)


def message(text="分析完成。"):
    return dict(type="message", role="assistant", content=[dict(type="output_text", text=text)])


def compare(threshold=0.001, marker="call_2"):
    return call("compare_threshold", json.dumps({"energy_threshold":threshold}), marker)


def sample(mode="compare", reference=True):
    return Session(DEMO_FILE.read_bytes(),DEMO_REF.read_bytes() if reference else b"",
                   Options(mode=mode)).plan()


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(api,"_settings",("","")))
        api.configure("gpt-fixture","fixture-for-local-testing")
        self.session=sample()
        self.requests=[]

    def run_plan(self,*outputs,question="判断两个节点并解释结果。",**kwargs):
        turns=iter(outputs)

        def receive(req):
            self.assertEqual(str(req.url),"https://api.openai.com/v1/responses")
            body=json.loads(req.content)
            self.requests.append(body)
            self.assertFalse(body["store"])
            self.assertFalse(body["parallel_tool_calls"])
            self.assertFalse(body["stream"])
            self.assertNotIn(self.session.run_id,str(body))
            self.assertNotIn(self.session.audio.digest,str(body))
            if self.session.reference is not None:
                self.assertNotIn(self.session.reference.digest,str(body))
            for field in ("fixture-for-local-testing","clean_sig","noisy_sig","active_mask",
                          "t_frames","ref.npz","demo.wav","filtered.wav","base64,"):
                self.assertNotIn(field,str(body))
            for tool in body["tools"]:
                self.assertEqual(tool["type"],"function")
                self.assertTrue(tool["strict"])
                schema=tool["parameters"]
                self.assertFalse(schema["additionalProperties"])
                self.assertCountEqual(schema["required"],schema["properties"])
            output=next(turns,None)
            self.assertIsNotNone(output,"Unexpected request or retry")
            return httpx.Response(200,json=dict(status="completed",output=output))

        return agent.answer(self.session,question,transport=httpx.MockTransport(receive),**kwargs)

    def test_planning_replay_and_read_only_comparison(self):
        original=self.session.report()
        reasoning={"type":"reasoning","encrypted_content":"opaque-ctx","summary":[]}
        result=self.run_plan([reasoning,call()],[compare()],[message()],allow_trials=True)
        self.assertEqual(self.session.report(),original)
        self.assertEqual(result["requests"],3)
        self.assertEqual(result["model"],"gpt-fixture")
        self.assertEqual(result["text"],"分析完成。")
        self.assertNotIn("opaque-ctx",str(result))
        self.assertEqual([r["tool_choice"] for r in self.requests],["auto","auto","none"])
        history=self.requests[-1]["input"]
        self.assertEqual(history[1],reasoning)
        self.assertEqual([item.get("call_id") for item in history[2:]],
                         ["call_1","call_1","call_2","call_2"])
        answers=[json.loads(item['output']) for item in history
                 if item.get("type")=="function_call_output"]
        self.assertEqual(answers,[item["result"] for item in result["calls"]])
        self.assertTrue(answers[0]["node1"]["passed"])
        self.assertTrue(answers[0]["node2"]["passed"])
        self.assertAlmostEqual(answers[0]["node2"]["score"],82.70,places=2)
        self.assertFalse(answers[1]["node2"]["passed"])
        self.assertTrue(answers[1]["comparison_only"])
        self.assertAlmostEqual(answers[1]["node2"]["score"],33.86,places=2)

    def test_spectrum_filter_detection_and_evaluation(self):
        self.session=sample(mode="fixed")
        names=["analyze_spectrum_tool","design_and_apply_notch_filter_tool",
               "detect_speech_events_stft_tool","evaluate_events"]
        result=self.run_plan(*[[call(name,marker=f"x_{i}")] for i,name in enumerate(names)],
                             [message()],budget=5)
        values=[entry["result"] for entry in result["calls"]]
        self.assertEqual(values[0]["targets_hz"],[50,1274])
        self.assertEqual(values[1]["poles"],4)
        self.assertEqual(values[2]["active_frames"],46)
        self.assertAlmostEqual(values[3]["node2"]["score"],66.26,places=2)
        self.assertFalse(values[3]["node2"]["passed"])

    def test_session_bound_measurements_and_no_literal_reference_data(self):
        signal = np.sin(2*np.pi*240*np.arange(2215)/8000)
        self.session = Session(dsp.write_wav(dsp.pcm16(.4*signal),8000),
                               options=Options(threshold=.001)).plan()
        result = self.run_plan([call("detect_speech_events_stft_tool")],
                               [call(marker="eval")],[message()])
        located,assessment = [item["result"] for item in result["calls"]]
        self.assertEqual(located["sample"],"local")
        self.assertEqual(located["intervals_s"],self.session.report()["events"])
        self.assertLessEqual(located["intervals_s"][-1][-1],self.session.audio.seconds)
        self.assertEqual(located["warnings"],assessment["events"]["warnings"])
        self.assertTrue(any("持续" in w for w in located["warnings"]))
        self.assertIsNone(assessment["node1"])
        self.assertIsNone(assessment["node2"])
        self.assertTrue(assessment["unavailable"])
        self.session = sample()
        self.assertNotEqual(self.run_plan([call()],[message()])["calls"][0]["result"]["events"]
                            ["intervals_s"],located["intervals_s"])

    def test_unavailable_comparison(self):
        for mode,reference,permission in [("fixed",True,True),("blind",True,True),
                                           ("compare",True,False),("compare",False,True)]:
            with self.subTest(mode=mode,reference=reference,permission=permission):
                self.session=sample(mode,reference)
                result=self.run_plan([call()],[message()],allow_trials=permission)
                self.assertNotIn("compare_threshold",[t["name"] for t in self.requests[-1]["tools"]])
                if not reference:
                    data=result["calls"][0]["result"]
                    self.assertIsNone(data["node1"])
                    self.assertIsNone(data["node2"])
                    self.assertTrue(data["unavailable"])
                with self.assertRaises(api.Problem):
                    self.run_plan([compare()],allow_trials=permission)
        self.session = sample()
        self.session.node1 = {**self.session.node1,"passed":False}
        with self.assertRaises(api.Problem):
            self.run_plan([compare()],allow_trials=True)

    def test_stop_on_bad_call(self):
        for output in ([message()],[call(),call(marker="other")],[call("unknown")],
                       [call(args='{"path":"dummy"}')],[call(args="[]")],
                       [call(args="{")],[call(marker="")],[call(marker="n"*201)],
                       [compare(0.0)],[compare(1)],[compare(False)],[compare("0.2")],
                       [call("compare_threshold",'{"energy_threshold":0.01,"energy_threshold":0.1}')],
                       [{"type":"unexpected"}]):
            with self.subTest(output=output):
                start=len(self.requests)
                with self.assertRaises(api.Problem):
                    self.run_plan(output,allow_trials=True)
                self.assertEqual(len(self.requests),start+1)

    def test_duplicate_id_tool_or_threshold(self):
        for first,second in [
            (call(),call("analyze_spectrum_tool")),
            (call(),call(marker="new")),
            (compare(),compare(marker="new")),
        ]:
            with self.subTest(first=first,second=second),self.assertRaises(api.Problem):
                self.run_plan([first],[second],allow_trials=True)
        with self.assertRaises(api.Problem):
            self.run_plan([compare(0.008,"a")],[compare(0.009,"b")],[compare(0.010,"c")],
                          budget=4,allow_trials=True)

    def test_six_turn_ceiling_and_final_text_only(self):
        calls = [[call("analyze_spectrum_tool",marker="a")],
                 [call("design_and_apply_notch_filter_tool",marker="b")],
                 [call("detect_speech_events_stft_tool",marker="c")],
                 [call(marker="d")],[compare(.01,"e")]]
        result = self.run_plan(*calls,[message()],allow_trials=True,budget=6)
        self.assertEqual((len(result["calls"]),result["requests"]),(5,6))
        self.assertEqual(self.requests[-1]["tool_choice"],"none")
        with self.assertRaises(api.Problem):
            self.run_plan(*calls,[compare(.005,"f")],allow_trials=True,budget=6)
        self.assertEqual(len(self.requests),12)

    def test_late_response_is_not_executed(self):
        timepoints = iter([0,0,agent.TIME_BUDGET+1])
        with patch.object(agent.Tools,"invoke",side_effect=AssertionError("late tool ran")) as invoke:
            with self.assertRaises(api.Problem):
                self.run_plan([call()],clock=timepoints.__next__)
            invoke.assert_not_called()
        self.assertEqual(len(self.requests),1)

    def test_refusal_malformed_message_and_disallowed_parameter(self):
        for item in ({"type":"message","role":"assistant","content":[{"type":"refusal"}]},
                     {**message(),"role":"user"},
                     {**message(),"content":[{"type":"output_text","text":None}]},
                     {**message(),"content":"bad"},
                     {"type":"reasoning","encrypted_content":"dummy"}):
            with self.subTest(item=item),self.assertRaises(api.Problem):
                self.run_plan([call()],[item])
        with self.assertRaises(api.Problem):
            self.run_plan([call("evaluate_events",'{"run_id":"other"}')])

    def test_budget_and_no_unrequested_retries(self):
        with self.assertRaises(api.Problem):
            self.run_plan([call()],[compare()],budget=2,allow_trials=True)
        self.assertEqual(len(self.requests),2)
        self.assertEqual(self.requests[-1]["tool_choice"],"none")
        with self.assertRaises(api.Problem):
            self.run_plan([call()],[message("")])
        self.assertEqual(len(self.requests),4)
        self.requests.clear()
        for options in [dict(budget=1),dict(budget=7),dict(budget=True),dict(allow_trials=1),
                        dict(question=" "),dict(question="q"*501),dict(question="sk-"+"z"*20),
                        dict(question="student_DEMO_noisy.wav"),dict(question=r"C:\audio.wav"),
                        dict(clock=iter([0,agent.TIME_BUDGET+1]).__next__)]:
            with self.subTest(options=options),self.assertRaises(api.Problem):
                self.run_plan(**options)
        api.configure("","")
        with self.assertRaises(api.Problem):
            self.run_plan()
        self.assertFalse(self.requests)


if __name__=="__main__":
    unittest.main(verbosity=2)
