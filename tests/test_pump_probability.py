import unittest
import numpy as np
from pump_probability import features, labels, fit_logistic, raw, train_predict

class ProbabilityTests(unittest.TestCase):
    def setUp(self):
        self.t=36000
        self.h={self.t+i*300:{"A_USDT":[100+i*.1,100000,0]} for i in range(-12,13)}
    def test_features_no_future(self):
        before=features(self.h,self.t)
        self.h[self.t+300]["A_USDT"][0]=1000
        self.assertEqual(before,features(self.h,self.t))
        self.assertEqual(len(before["A_USDT"]),11)
    def test_label_and_missing(self):
        self.h[self.t+300]["A_USDT"][0]=104
        self.assertEqual(labels(self.h,self.t,"A_USDT",15,3),1)
        del self.h[self.t+600]
        self.assertIsNone(labels(self.h,self.t,"A_USDT",15,3))
    def test_no_probability_without_history(self):
        self.assertEqual(train_predict(self.h,self.t)["rows"],[])
    def test_logistic(self):
        x=np.arange(100,dtype=float).reshape(-1,1)
        y=(x[:,0]>50).astype(int)
        p=raw(fit_logistic(x,y),x)
        self.assertTrue(np.all(np.isfinite(p)))
        self.assertLess(p[0],p[-1])
