import unittest
from pump_live_probability import live_predict, MODEL_MAX_AGE
from pump_candle_model import VERSION, STEP

class LiveProbabilityTests(unittest.TestCase):
    def test_inference_gates(self):
        end=300*1000
        key="15m_3pct"
        params={"model":[[0]*18,[1]*18,[0]*18,0],
                "calibration":[[0],[1],[0],0]}
        report={"ts":end-3600,"model":VERSION,"models":{key:params},
                "targets":{key:{"status":"validated"}},"rows":[{"coin":"X_USDT"}]}
        def fetch(s,e,d):
            return {e-i*STEP:(1,1.01,.99,1,100) for i in range(1,290)}
        live=live_predict(report,end,fetch,lambda:end+10)
        self.assertEqual(live["status"],"ready")
        self.assertEqual(live["rows"][0][key],50)
        self.assertEqual(live_predict(report,end,fetch,lambda:end+300)["rows"],[])
        report["targets"][key]["status"]="failed_validation"
        self.assertEqual(live_predict(report,end,fetch,lambda:end)["status"],"no_validated_targets")
        report["ts"]=end-MODEL_MAX_AGE-1
        self.assertEqual(live_predict(report,end,fetch,lambda:end)["status"],"model_unavailable")
