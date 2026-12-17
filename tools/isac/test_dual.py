import unittest
import json
import tempfile
import time
from pathlib import Path
import numpy as np
from dual import fuse, combine
from telemetry import radio, subscriber


class TestDiversity(unittest.TestCase):
    def sample(self, stamp=1, level=-85., alias=-10):
        r=np.arange(12.)
        v=np.arange(-50,51)*.1
        z=np.full((len(v),len(r)),level)
        z[60,6]=-44
        data=(r,v,z,np.zeros(12),v,v,v)
        return (data,z,alias,[(6.,1.)]),dict(stamp=stamp,aligned=True,raw_rd=z,rejected=0)

    def test_power(self):
        self.assertAlmostEqual(float(combine(0.,-10.,.5)),10*np.log10(.55))

    def test_offset(self):
        with self.assertRaises(ValueError):
            fuse(self.sample(),self.sample(stamp=2))

    def test_consensus(self):
        data,diag,mode=fuse(self.sample(),self.sample())
        self.assertEqual(len(data[-1]),1)
        self.assertTrue(np.allclose(data[-1][0],[6,1]))
        self.assertIn("50%",mode)

    def test_quality(self):
        self.assertIn("RX2",fuse(self.sample(alias=-1), self.sample())[2])


class TestPhone(unittest.TestCase):
    synthetic_id = "999".zfill(15)
    mac="""UE RNTI 000b PCI 0 CU-UE-ID 1 in-sync PH 30 dB PCMAX 19 dBm, average RSRP -92
UE 000b: CSI [CQI 9 RI 1 PMI (0,0)]
UE 000b: dlsch_rounds 2/0, dlsch_errors 0, BLER 0.01 MCS (1) 17
UE 000b: LCID 4, goodput DL  42.1 UL  0.09 Mbps
"""
    rrc="""UE 0 CU UE ID 1 DU UE ID 11 RNTI 000b S-TMSI 75bcd15:
resultSSB: RSRP -93 dBm RSRQ -10.5 dB SINR 14.5 dB"""
    def test_measurements(self):
        d=radio(self.mac,self.rrc)
        self.assertEqual([d[k] for k in ('dlmcs','dlbler','dl','cqi','rsrq')],["17","0.01","42.1","9","-10.5"])
        self.assertNotIn('ss',radio(self.mac,self.rrc.replace('000b','000c')))
        self.assertNotIn("rnti",radio(self.mac*2,self.rrc))

    def test_registered(self):
        d=radio(self.mac,self.rrc)
        row=f"|1|5GMM-REGISTERED|{self.synthetic_id}|{12345678:020d}|0x01|0x03|"
        self.assertEqual(subscriber(d,row),self.synthetic_id)
        self.assertIsNone(subscriber(d,row.replace("0x01","0x02")))
        self.assertIsNone(subscriber(d,row.replace("REGISTERED","DEREGISTERED")))
        self.assertIsNone(subscriber(d,row+"\n"+row.replace("999","998")))

    def test_rrc_session(self):
        rrc = self.rrc+"\nPDU session ID 1 status established\nPDU session ID 2 status released"
        self.assertEqual(radio(self.mac,rrc)["sessions"],[1])
        self.assertNotIn("sessions",radio(self.mac,rrc.replace("000b","000c")))

    def test_mask_and_timeout(self):
        from PyQt5.QtWidgets import QApplication
        from phone_panel import PhonePanel
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"ue.json"
            d=dict(imsi=self.synthetic_id,time=time.time(),dlbler=".011")
            p.write_text(json.dumps(d))
            panel=PhonePanel(p)
            imsi=panel.cells[1][1]
            self.assertNotIn(self.synthetic_id,imsi.text())
            d.update(ip="198.51.100.5")
            p.write_text(json.dumps(d))
            panel.refresh()
            self.assertEqual(panel.cells[2][1].text(), '—')
            d["ip_source"]="SMF"
            p.write_text(json.dumps(d))
            panel.refresh()
            self.assertEqual(panel.cells[2][1].text(), d["ip"])
            panel.reveal.click()
            self.assertEqual(imsi.text(),d['imsi'])
            self.assertIn('1.10%',panel.cells[9][1].text())
            d["time"]-=8
            p.write_text(json.dumps(d))
            panel.refresh()
            self.assertEqual(imsi.text(),'—')
            panel.close()
