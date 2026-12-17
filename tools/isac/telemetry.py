"""Single-UE radio counters and core-network identity, collected off the UI thread."""
from smf_sessions import SmfReader
import sys
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time


def match(out, names, pattern, line):
    m = re.search(pattern, line)
    if m:
        out.update(zip(names.split(), m.groups()))


def radio(mac, rrc):
    users = re.split(r"(?m)^UE RNTI ", mac)[1:]
    active = [u for u in users if u and " in-sync" in u.splitlines()[0]]
    if len(active) != 1:
        return {"status": "等待同步终端" if not active else "多终端，暂停单机关联"}
    block = active[0]
    d = {"rnti": block.split()[0], "status": "已同步"}
    match(d, "cu", r"CU-UE-ID (\d+)", block)
    match(d, "ph pcmax", r"PH (-?\d+) dB PCMAX (-?\d+)", block)
    match(d, "rsrp", r"average RSRP (-?[\d.]+)", block)
    match(d, "cqi ri pmi", r"CQI (\d+) RI (\d+) PMI \(([^)]+)\)", block)
    match(d, "dl ul", r"goodput DL\s+([\d.]+) UL\s+([\d.]+) Mbps", block)
    for key in ("dl", "ul"):
        for line in block.splitlines():
            if key+"sch_rounds" not in line:
                continue
            match(d, key+"err", r"sch_errors (\d+)", line)
            match(d, key+"bler "+key+"mcs", r"BLER ([\d.]+) MCS \(\d+\) (\d+)", line)
            if key == "ul":
                match(d, "snr rssi", r"SNR (-?[\d.]+).*RSSI (-?[\d.]+)", line)
    match(d, "idle prbs dlmcs grant dl sdu_bytes",
          r"ISAC idle_grants (\d+) last_prbs (\d+) last_mcs (\d+) grant_mbps ([\d.]+) sdu_mbps ([\d.]+) sdu_bytes (\d+)", block)
    for report in re.split(r"(?m)^UE \d+ CU UE ID ", rrc)[1:]:
        if report.split() and report.split()[0] == d.get("cu") and ("RNTI "+d["rnti"]+" ") in report:
            d["sessions"] = sorted(set(int(x) for x in re.findall(
                r"PDU session ID (\d+) status established\b", report)))
            match(d, "tmsi", r"S-TMSI ([0-9a-fA-F]+)", report)
            match(d, "ss rsrq sinr", r"resultSSB: RSRP (-?[\d.]+) dBm RSRQ (-?[\d.]+) dB SINR (-?[\d.]+)", report)
    return d


def subscriber(d, log):
    if not d.get("tmsi") or not d.get("cu"):
        return None
    # OAI's fixed-width table can truncate the last decimal TMSI digit.
    suffix = str(int(d["tmsi"], 16))
    rows = log.rsplit("UEs' Information", 1)[-1]
    candidates = set()
    for row in rows.splitlines():
        cols = [x.strip() for x in row.split('|')]
        if len(cols) < 7 or cols[2] != "5GMM-REGISTERED":
            continue
        if not re.fullmatch(r'\d{14,16}', cols[3]) or not re.fullmatch(r'0x[\da-fA-F]+', cols[5]):
            continue
        guti = cols[4]
        if int(cols[5], 16) == int(d["cu"]) and (guti.endswith(suffix) or
                (len(guti) == 20 and len(suffix) >= 8 and guti.endswith(suffix[:-1]))):
            candidates.add(cols[3])
    return candidates.pop() if len(candidates) == 1 else None


def registration():
    try:
        return subprocess.check_output(["docker","logs","--since","30s","--tail","350","oai-amf"],
                                       stderr=subprocess.STDOUT, timeout=2, text=True, errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def fresh(path):
    try:
        if time.time()-path.stat().st_mtime < 5:
            return path.read_text(errors="replace")
    except OSError:
        pass
    return ""


if __name__ == "__main__":
    run, out = map(Path, sys.argv[1:])
    smf = SmfReader()
    while True:
        begin = time.monotonic()
        d = radio(fresh(run/"nrMAC_stats.log"), fresh(run/"nrRRC_stats.log"))
        if d.get("rnti"):
            imsi = subscriber(d, registration())
            if imsi:
                d["imsi"] = imsi
                ip = smf.address(imsi, d.get("sessions"))
                if ip:
                    d.update(ip=ip, ip_source="SMF")
        d.pop("tmsi", None)
        d["time"] = time.time()
        with tempfile.NamedTemporaryFile("w", dir=out.parent, delete=False) as f:
            json.dump(d, f)
        os.replace(f.name, out)
        time.sleep(max(.05, begin+1-time.monotonic()))
