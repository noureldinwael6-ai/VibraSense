"""Run from fresh extraction using the dedicated test venv. Logs go outside that tree."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[2]
SUITES={'base':['tools/m1/verify.py','--browser','--launcher']}
for number in range(2,7):
    SUITES['m'+str(number)]=[f'tools/m{number}/browser.py']
for name in ('controls','campaign','ruler'):
    SUITES[name]=[f'tools/m6/{name}.py']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs',type=Path)
    parser.add_argument('--only',nargs='+',choices=list(SUITES))
    args=parser.parse_args()
    args.logs.mkdir(exist_ok=True,parents=True)
    assert Path(sys.prefix).resolve()==ROOT/'.venv'
    failed=[]
    for name in args.only or SUITES:
        start=time.monotonic()
        with tempfile.TemporaryDirectory(prefix='vs-release-') as tmp, (args.logs/(name+'.log')).open('x',encoding='utf8') as log:
            env={k:v for k,v in os.environ.items() if not k.startswith(('VIBRASENSE_','NUMBA_','PYTHON','M6_'))}
            env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',PYTHONUNBUFFERED='1',
                       PYTHONPATH=str(ROOT/'studio'),VIBRASENSE_DATA_DIR=str(Path(tmp)/'profile'),
                       OPENBLAS_NUM_THREADS='1',NUMBA_NUM_THREADS='2',NUMBA_CACHE_DIR=str(Path(tmp)/'cache'))
            cmd=[sys.executable,'-B',*SUITES[name]]
            print('RUN',*cmd,flush=True)
            print('RUN',*cmd,file=log,flush=True)
            proc=subprocess.run(cmd,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            print(name,'exit',proc.returncode,'seconds',round(time.monotonic()-start,2),file=log)
            if proc.returncode:
                failed.append(name)
    if failed:
        raise SystemExit('Failed '+str(failed))
    print('PASS all requested suites')


if __name__=='__main__':
    main()
