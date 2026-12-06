"""Local live-run coordination. No GitHub writes; PID reuse cannot signal another process."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

IDENTITY = Path('build/live.pid')
PHASES = {'start','v1','self-healed','v2','reverted','complete','stop'}


def process_identity(pid):
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()
        command = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        if fields[0] == 'Z' or b'tools/rehearsal/run.py' not in command or b'live-branch' not in command:
            return None
        return {'pid':pid,'starttime':fields[19]}
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None


def alive(identity):
    return process_identity(identity['pid']) == identity


def main():
    phase = sys.argv[1]
    assert phase in PHASES
    if phase == 'start':
        Path('build').mkdir(mode=0o700,exist_ok=True)
        assert not IDENTITY.exists(), 'Refuse an existing live-run identity'
        descriptor = os.open('build/live-private.log',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(descriptor,'wb') as stream:
            process = subprocess.Popen([sys.executable,'tools/rehearsal/run.py','--mode','live-branch'],
                                       stdout=stream,stderr=stream,start_new_session=True)
        identity = None
        for _ in range(20):
            identity = process_identity(process.pid)
            if identity: break
            if process.poll() is not None: break
            time.sleep(0.1)
        assert identity, 'Owned live runner did not start'
        descriptor = os.open(IDENTITY,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(descriptor,'w') as stream:
            json.dump(identity,stream)
        return
    if not IDENTITY.exists():
        if phase == 'stop': return
        raise SystemExit('Owned live-run identity is absent')
    identity = json.loads(IDENTITY.read_text())
    assert set(identity) == {'pid','starttime'} and isinstance(identity['pid'],int) and str(identity['starttime']).isdigit()
    if phase == 'stop':
        if alive(identity):
            os.kill(identity['pid'],signal.SIGTERM)
            end = time.monotonic()+120
            while alive(identity) and time.monotonic()<end:
                time.sleep(2)
            if alive(identity): raise SystemExit('Owned acceptance process did not finish cleanup')
        return
    end = time.monotonic()+720
    while time.monotonic()<end:
        summary = Path('build/evidence/summary.json')
        if phase == 'complete' and summary.exists():
            report = json.loads(summary.read_text())
            assert all(report['cleanup'].values())
            print('Live Git acceptance and cleanup verified')
            return
        marker = Path('build/evidence')/(phase+'.ready')
        if phase != 'complete' and (marker.exists() or summary.exists()):
            print('Observed phase:',phase)
            return
        if not alive(identity): raise SystemExit('Owned acceptance run failed; private logs were not published')
        time.sleep(2)
    raise SystemExit('Bounded phase wait expired')


if __name__ == '__main__':
    main()
