"""Exercise the Windows development batch file with a disposable, redirected LocalAppData."""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT/'.work/m81d-firmware'
MANIFEST = ROOT/'evidence/m8/1d/firmware/manifest.json'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_firmware(work, manifest):
    import verify_firmware

    expected = json.loads(manifest.read_text(encoding='utf-8-sig'))
    actual = verify_firmware.inspect(work)
    require(actual == expected, 'Local firmware differs from the M8.1D build manifest.')
    image = 'build/' + verify_firmware.NAME + '.bin'
    caps = re.findall(rb'\|M1\|[^\x00\r\n]+', (work/image).read_bytes())
    require(any({b'RAW1', b'EVID1'} <= set(line.split(b'|')) for line in caps),
            'Missing RAW1 or EVID1 in the local firmware capability string.')
    print('PASS local firmware matches manifest, RAW1 and EVID1 present', actual['fqbn'])
    print('Application image SHA256', actual['artifacts'][image]['sha256'])


def check_routes(schema):
    run = '{boot_id}/{recording_id}/'
    paths = schema['paths']
    for method, routes in (
        ('post', ['start', 'resume', 'mark', 'stop', run+'references', run+'release']),
        ('get', ['archives', run+'references', run+'release', run+'workflow', run+'bundle']),
    ):
        for route in routes:
            path = '/api/raw/' + route
            require(method in paths.get(path, {}), f'Missing {method.upper()} {path}')
    print('PASS guided recording, recovery, review and evidence routes in served API')


def main(commissioning=False):
    if os.name != 'nt':
        raise SystemExit('Requires Windows')
    if commissioning:
        print('Offline commissioning check. The installed firmware and instrument remain unverified.')
        check_firmware(WORK, MANIFEST)
    with tempfile.TemporaryDirectory(prefix='VS development ') as temp:
        target = Path(temp)/'VibraSenseCodex-M8-Dev'
        log = Path(temp)/'launch.log'
        env = dict(os.environ,LOCALAPPDATA=temp,VIBRASENSE_NO_BROWSER='1',
                   VIBRASENSE_CODEX_DATA_DIR=str(Path(temp)/'unused'))
        with log.open('wb') as out:
            proc = subprocess.Popen(['cmd.exe','/d','/c','call','Start VibraSense Dev.bat'],
                                    cwd=ROOT,env=env,stdout=out,stderr=subprocess.STDOUT)
            url = None
            try:
                deadline = time.monotonic()+90
                while time.monotonic()<deadline:
                    url = re.search(rb'http://127\.0\.0\.1:\d+',log.read_bytes())
                    if url:
                        break
                    if proc.poll() is not None:
                        raise RuntimeError(log.read_bytes()[-500:])
                    time.sleep(.25)
                else:
                    raise TimeoutError('No development server URL')
                local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                def get(path):
                    with local.open(url.group().decode()+path,timeout=10) as response:
                        return response.read()
                h = json.loads(get('/api/health'))
                require(h['ok'] and not h['portable'] and h['offline'] and Path(h['data_dir'])==target,
                        'Expected the offline development server in the temporary profile.')
                require((target/'vibrasense.sqlite3').is_file() and not (Path(temp)/'unused').exists(),
                        'Could not verify database isolation.')
                print('PASS Windows source launch, offline mode and separate temporary database',h['release'])
                require(b'VibraSense' in get('/') and get('/web/app.js')==(ROOT/'studio/web/app.js').read_bytes(),
                        'Served interface does not match the development source.')
                require(json.loads(get('/api/status'))['connected'] is False, 'Expected a disconnected test server.')
                print('PASS served current source UI and disconnected status')
                if commissioning:
                    check_routes(json.loads(get('/openapi.json')))
            finally:
                # Resolve the loopback listener and verify the disposable profile again.
                if proc.poll() is None and url:
                    address = url.group().decode().split('//')[1]
                    sockets = subprocess.check_output(['netstat','-ano','-p','tcp'],text=True)
                    owner = re.search(r'TCP\s+'+re.escape(address)+r'\s+0\.0\.0\.0:0\s+LISTENING\s+(\d+)',sockets)
                    if not owner or Path(json.loads(get('/api/health'))['data_dir']) != target:
                        raise RuntimeError('Could not identify this test listener')
                    os.kill(int(owner[1]),signal.SIGTERM)
                proc.wait(timeout=10)
    print('PASS private server stopped and temporary profile removed')
    if commissioning:
        print('PASS offline preflight only. Physical commissioning is pending.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commissioning', action='store_true',
                        help='Also verify the local firmware build and guided recording API.')
    try:
        main(parser.parse_args().commissioning)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f'FAIL development check. {exc}') from exc
