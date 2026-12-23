import os
import unittest
from tools.benchmark_native_gate import owned_host_probe


@unittest.skipUnless(os.name=='nt','Windows native gate')
class NativeGateRuntimeTests(unittest.TestCase):
    def test_actual_native_gate_idle_affinity_expiry_and_reentrancy(self):
        report=owned_host_probe(2000)
        self.assertEqual(report['idle_js_callbacks'],0)
        self.assertEqual(report['wrong_thread_callbacks'],0)
        self.assertEqual(report['delivered_requests'],2)
        self.assertEqual(report['expired_requests_executed'],0)
        self.assertFalse(report['game_accessed'])
        old,new=report['results']
        self.assertEqual(old['js_callbacks'],4*2000*3)
        self.assertEqual(new['js_callbacks'],0)
