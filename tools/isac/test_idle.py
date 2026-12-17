"""Regression checks for force_dl_schedule telemetry and loss of input."""
import unittest
from telemetry import radio


class IdlePanelTest(unittest.TestCase):
    def test_grant_is_not_payload(self):
        mac = """UE RNTI abcd PCI 0 CU-UE-ID 1 in-sync PH 30 dB PCMAX 21 dBm
UE abcd: dlsch_rounds 1810/0, dlsch_errors 0, BLER 0.00012 MCS (1) 17
UE abcd: ISAC idle_grants 1802 last_prbs 273 last_mcs 2 grant_mbps 27.92 sdu_mbps 0.000 sdu_bytes 346
UE abcd: LCID 1,2,4, goodput DL   27.92 UL  0.00 Mbps"""
        d=radio(mac,"")
        self.assertEqual((d['idle'],d['grant'],d['dl'],d['dlmcs'],d['prbs']),("1802","27.92","0.000","2","273"))
        d=radio(mac.replace('sdu_mbps 0.000','sdu_mbps 1.112'),"")
        self.assertEqual(d['dl'],"1.112")

    def test_no_established_session(self):
        d=radio("UE RNTI 000b PCI 0 CU-UE-ID 1 in-sync", "UE 0 CU UE ID 1 DU UE ID 11 RNTI 000b S-TMSI 75bcd15:")
        self.assertFalse(d.get("sessions"))

    def test_missing_ue(self):
        self.assertNotIn("rnti",radio("UE RNTI ",""))
