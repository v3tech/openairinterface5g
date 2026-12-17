import time
import unittest
from smf_sessions import Sessions, SmfReader

# Synthetic subscriber IDs and RFC 5737 addresses only.
A="1".zfill(15)
B="2".zfill(15)


class SessionsTest(unittest.TestCase):
    def setUp(self):
        self.sessions=Sessions()

    def log(self, user=A, ip="198.51.100.22", seid=71, sid=0, dnn=""):
        for line in ("SMF CONTEXT:", "SUPI:\timsi-"+user, "PDU SESSION:",
                     "PDU Session ID:\t"+str(sid), "DNN:\t"+dnn,
                     "PAA IPv4:\t"+ip, "SEID:\t"+str(seid)):
            self.sessions.feed(line)

    def test_single_fallback(self):
        self.log()
        self.assertEqual(self.sessions.address(A,[1]),"198.51.100.22")
        for args in [(None,[1]),(B,[1]),(A,[]),(A,[1,2])]:
            self.assertIsNone(self.sessions.address(*args))

    def test_release(self):
        self.log()
        self.sessions.feed("Received N4 Session Deletion Response sender teid 0x47  pfcp_tx_id 62DC")
        self.assertIsNone(self.sessions.address(A,[1]))

    def test_reassign(self):
        self.log()
        self.log(B, seid=72)
        self.assertIsNone(self.sessions.address(A,[1]))
        self.assertEqual(self.sessions.address(B,[1]),"198.51.100.22")

    def test_multiple(self):
        self.log()
        self.log(ip="198.51.100.3",seid=72)
        self.assertIsNone(self.sessions.address(A,[1]))

    def test_bearer(self):
        self.log(dnn="internet",sid=3)
        self.assertIsNone(self.sessions.address(A,[1]))
        self.assertEqual(self.sessions.address(A,[3]),"198.51.100.22")

    def test_no_unrelated_ip(self):
        self.log(ip="0.0.0.0")
        self.log(dnn="ims")
        self.sessions.feed("UE IPv4 Address 198.51.100.44")
        self.assertIsNone(self.sessions.address(A,[1]))

    def test_stale(self):
        reader=SmfReader.__new__(SmfReader)
        self.log()
        reader.current=(time.time()-31,self.sessions)
        self.assertIsNone(reader.address(A,[1]))
