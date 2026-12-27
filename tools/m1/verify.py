"""Run the checkpoint suite under private profiles without overwriting milestone evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]


def verify():
    parser=argparse.ArgumentParser()
    parser.add_argument('--browser',action='store_true',help='Exercise served workflow with Chrome and a software serial port')
    parser.add_argument('--launcher',action='store_true',help='Also exercise the installed Windows launcher and restore')
    parser.add_argument('--manifest',action='store_true',help='Check files against the frozen M1 manifest')
    args=parser.parse_args()
    if args.manifest:
        index=json.loads((ROOT/'evidence/m1/manifest.json').read_bytes())
        for item in index['files']:
            path=ROOT/item['path']
            if hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:
                raise ValueError(f'Changed since M1: {path}')
        print('PASS M1 hashes',len(index['files']),flush=True)
    with tempfile.TemporaryDirectory(prefix='vs-m1-') as tmp:
        profile=Path(tmp)
        env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',
                 VIBRASENSE_DATA_DIR=str(profile/'data'),NUMBA_CACHE_DIR=str(profile/'numba'))
        def run(command):
            subprocess.run(command,env=env,cwd=ROOT/'studio',check=True)
        python=[sys.executable,'-B','-X','utf8']
        run([*python,'-m','pytest','-p','no:cacheprovider','-q','--tb=short','tests'])
        for name in ('web/app.js','tests/render_smoke.cjs'):
            (profile/name).parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT/'studio'/name,profile/name)
        run(['node','--check',profile/'web/app.js'])
        run(['node',profile/'tests/render_smoke.cjs'])
        if args.browser:
            run([*python,ROOT/'tools/m1/browser_acceptance.py'])
        if args.launcher:
            if not (ROOT/'.venv/Scripts/python.exe').is_file():
                raise SystemExit('The optional Windows launcher test requires an installed workspace environment.')
            run([*python,'-c',"import sys,pathlib;sys.path.insert(0,'../tools/m0');import live_demo;"
                 "live_demo.OUT=pathlib.Path(sys.argv[1]);live_demo.run()",tmp])
    print('PASS requested software checks')


if __name__=='__main__':
    verify()
