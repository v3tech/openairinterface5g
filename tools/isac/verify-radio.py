'''Read-only commissioning test for both radios and the SRS feed.'''
from pathlib import Path
import sys
import time

from indoor import HOP, CPI_BLOCKS
from processing import CaptureRings
from slot_sync import check_slots, recent, validate_frame, PERIOD, RECORDS
from srs import SRS, spectrum


def verify(root, delay):
    ports = [CaptureRings(root, name) for name in ('rx', 'rx2')]
    before = min(port.latest() for port in ports)
    # Check all transfers across ten seconds, not just windows with payload.
    logs = {side: recent(root, side, RECORDS) for side in ('tx','tx2','rx','rx2') if (root/f'{side}.iq').exists()}
    end = min(int(log['hw'][-1]) for log in logs.values()) // PERIOD * PERIOD
    for tx in ('tx','tx2') if 'tx2' in logs else ('tx',):
        for port in ports:
            print(tx, port.rx_name, check_slots(logs[tx], logs[port.rx_name], end-2000*PERIOD, 2000))
    time.sleep(.2)
    last = min(port.latest() for port in ports)
    if last <= before:
        raise ValueError('采集时戳未前进')
    for port in ports:
        print(port.rx_name, validate_frame(root, port.block(last, True), delay, rx_name=port.rx_name))
    ul = spectrum(SRS(root).read((last-CPI_BLOCKS+1)*HOP))
    print('SRS', ul.valid, ul.coherence)


if __name__ == '__main__':
    verify(Path(sys.argv[1]), int(sys.argv[2]))
