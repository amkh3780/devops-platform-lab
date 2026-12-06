"""Workflow coordination via local markers; no GitHub write token or private log output."""
import json
import os
from pathlib import Path
import signal
import sys
import time

phase = sys.argv[1]
assert phase in {'v1','self-healed','v2','reverted','complete','stop'}
pid = int(Path('build/live.pid').read_text())

def alive():
    try:
        os.kill(pid, 0)
        # A zombie is completed, not an actively running acceptance process.
        stat = Path(f'/proc/{pid}/stat')
        return not stat.exists() or stat.read_text().split()[2] != 'Z'
    except ProcessLookupError:
        return False

if phase == 'stop':
    if alive():
        os.kill(pid, signal.SIGTERM)
        end = time.monotonic()+120
        while alive() and time.monotonic() < end:
            time.sleep(2)
        if alive():
            raise SystemExit('Owned acceptance process did not finish cleanup')
    raise SystemExit(0)

end = time.monotonic()+720
while time.monotonic() < end:
    summary = Path('build/evidence/summary.json')
    if phase == 'complete' and summary.exists():
        report = json.loads(summary.read_text())
        assert all(report['cleanup'].values())
        print('Live Git acceptance and cleanup verified')
        break
    marker = Path('build/evidence')/(phase+'.ready')
    if phase != 'complete' and (marker.exists() or summary.exists()):
        print('Observed phase:',phase)
        break
    if not alive():
        raise SystemExit('Owned acceptance run failed; private logs were not published')
    time.sleep(2)
else:
    raise SystemExit('Bounded phase wait expired')
