"""Read the local SMF's session context snapshots without blocking radio telemetry."""
from datetime import datetime
from ipaddress import IPv4Address
import re
import subprocess
import threading
import time


class Sessions:
    def __init__(self):
        self.by_seid = {}
        self.pending = None

    def feed(self, line):
        line = line.strip()
        if 'Session Deletion Response sender teid' in line:
            m = re.search(r'sender teid (0x[0-9a-fA-F]+)', line)
            if m:
                self.by_seid.pop(int(m[1], 16), None)
            self.pending = None
        elif line == 'SMF CONTEXT:':
            self.pending = {}
        elif self.pending is not None:
            if line.startswith('['):
                self.pending = None
                return
            key, _, value = line.partition(':')
            value = value.strip()
            if key == 'SUPI':
                if not re.fullmatch(r'imsi-\d{14,16}', value):
                    self.pending = None
                    return
                self.pending = {'imsi': value[5:]}
            elif key == 'PDU SESSION':
                self.pending = {k:v for k,v in self.pending.items() if k == 'imsi'}
            elif key in ('PDU Session ID', 'DNN', 'PAA IPv4'):
                self.pending[key] = value
            elif key == 'SEID':
                block, self.pending = self.pending, None
                try:
                    seid = int(value)
                    ip = IPv4Address(block["PAA IPv4"])
                    entry = (block["imsi"], int(block["PDU Session ID"]), block.get("DNN",""), str(ip))
                except (ValueError, KeyError):
                    return
                if seid <= 0 or ip.is_unspecified or ip.is_multicast or ip.is_loopback:
                    return
                for old, record in list(self.by_seid.items()):
                    if record[3] == str(ip):
                        del self.by_seid[old]
                self.by_seid[seid] = entry

    def address(self, imsi, ids):
        # The deployed build prints ID 0 and a blank DNN in some summaries.
        # Permit that fallback only with a single active bearer and one address.
        if not imsi or not ids:
            return None
        ips = {ip for user, sid, dnn, ip in self.by_seid.values()
               if user == imsi and dnn in ('', 'internet') and
               (sid in ids or (sid == 0 and len(ids) == 1))}
        return next(iter(ips)) if len(ips) == 1 else None


class SmfReader:
    def __init__(self):
        self.current = None
        threading.Thread(target=self.follow, daemon=True).start()

    def address(self, imsi, ids):
        cache = self.current
        if cache and 0 <= time.time()-cache[0] < 30:
            return cache[1].address(imsi, ids)
        return None

    def follow(self):
        while True:
            try:
                self.read_stream()
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
            self.current = None
            time.sleep(5)

    def read_stream(self):
        # Replay only the currently running SMF lifetime. No per-refresh log scan.
        start = subprocess.check_output(
            ['docker','inspect','-f','{{if .State.Running}}{{.State.StartedAt}}{{end}}','oai-smf'],
            stderr=subprocess.DEVNULL, timeout=3, text=True).strip()
        if not start:
            return
        sessions = Sessions()
        proc = subprocess.Popen(['docker','logs','-t','--since',start,'--follow','oai-smf'],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        caught_up = False
        recent = time.strftime('%Y-%m-%dT%H:%M', time.gmtime(time.time()-30)).encode()
        try:
            for raw in proc.stdout:
                stamp, _, msg = raw.partition(b' ')
                if len(stamp)<20 or stamp[10:11] != b'T':
                    continue
                # Filter the verbose heartbeat stream before decoding.
                if sessions.pending is not None or b'SMF CONTEXT:' in msg or b'Deletion Response sender teid' in msg:
                    sessions.feed(msg.decode(errors='replace'))
                if stamp[:16] < recent:
                    continue
                ts = datetime.fromisoformat(stamp[:19].decode()+'+00:00').timestamp()
                # Publish an immutable view only after replay has caught up.
                age = time.time()-ts
                if not caught_up:
                    caught_up = 0 <= age < 2
                if caught_up and 0 <= age < 30:
                    snap = Sessions()
                    snap.by_seid = sessions.by_seid.copy()
                    self.current = ts, snap
        finally:
            proc.terminate()
            proc.wait(timeout=3)
            proc.stdout.close()
