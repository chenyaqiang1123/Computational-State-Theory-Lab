import unittest
from experiments.exp001 import run, experiment
class TestPolicy(unittest.TestCase):
    def test_hit(self):
        self.assertEqual(run([0,0],{0:10},1,'lru'),{'cost':11,'hits':1})
    def test_uniform(self):
        self.assertTrue(all(r['saving']==0 for r in experiment() if r['mode']=='uniform'))
    def test_expensive(self):
        self.assertLess(run([0,1,0],{0:100,1:10},1,'cost')['cost'],run([0,1,0],{0:100,1:10},1,'lru')['cost'])
