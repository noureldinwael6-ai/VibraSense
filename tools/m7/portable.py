"""Cold Windows batch test. Run with an external controller Python and Chrome."""
import ctypes as ct
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.request import build_opener,ProxyHandler,Request

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.m0.live_demo import server


def profile(url):
    address=url.split('//')[1]
    sockets=subprocess.check_output(['netstat','-ano','-p','tcp'],text=True)
    pid=int(re.search(r'TCP\s+'+re.escape(address)+r'\s+0.0.0.0:0\s+LISTENING\s+(\d+)',sockets)[1])
    kernel=ct.windll.kernel32
    kernel.OpenProcess.restype=ct.c_void_p
    handle=ct.c_void_p(kernel.OpenProcess(0x0410,False,pid))
    try:
        # PROCESS_MEMORY_COUNTERS has two DWORDs followed by eight SIZE_T values on x64.
        values=(ct.c_size_t*9)()
        times=[ct.c_uint64() for _ in range(4)]
        assert handle and ct.windll.psapi.GetProcessMemoryInfo(handle,ct.byref(values),ct.sizeof(values))
        assert kernel.GetProcessTimes(handle,*(ct.byref(v) for v in times))
        print('Studio process CPU seconds',round((times[2].value+times[3].value)/1e7,3),
              'peak working set MiB',round(values[1]/2**20,1),flush=True)
    finally:
        kernel.CloseHandle(handle)


def exercise(temp,shots,smoke):
    start=time.monotonic()
    data=temp/'cold profile'
    local=build_opener(ProxyHandler({}))
    with server(data,temp/'launch.log') as (url,env):
        def raw(path,body=None):
            payload=json.dumps(body).encode() if body is not None else None
            with local.open(Request(url+'/api/'+path,data=payload,headers={'Content-Type':'application/json'}),timeout=65) as r:
                return r.read()
        def api(*args):
            return json.loads(raw(*args))
        h=api('health')
        assert h['ok'] and h['v6'] and h['offline'] and Path(h['data_dir'])==data,h
        assert h['release'] in api('verification')['software_release']
        assert 'portable=True' in (data/'logs/startup.log').read_text()
        print('PASS cold batch startup seconds',round(time.monotonic()-start,3),'offline, V6 enabled, new profile',flush=True)
        profile(url)
        assert b'VibraSense' in local.open(url,timeout=10).read()
        if smoke:
            assert b'WITHHOLD_PHYSICAL_RESULT' in raw('analysis/'+job(api,'analysis',dict(recording='mathlab-11001'))+'/output/json')
            print('PASS quick synthetic replay and version receipt')
            return
        ident=job(api,'analysis',dict(recording='mathlab-11001',mode='research'))
        result=api('analysis/'+ident+'/output/json')
        bad=[r for r in result['rows'] if r['status']=='error' or r['weight']!=0 or not r['withhold']]
        assert not bad and len(result['rows'])==19 and result['physical_cP'] is None,str(bad)[:900]
        print('PASS 19 research rows, physical withheld, fixture',result['sha256'],flush=True)
        events=[json.loads(s) for s in raw('scientist/ask',dict(kind='analysis',id=ident,
                question='Which reports explain viscosity and damping?',local_model=True)).splitlines()]
        assert events[0]['event']=='report' and '.pdf' in json.dumps(events[0]).lower(),list(events[0]['cards'])
        assert events[-1]['event']=='fallback' and 'disabled' in events[-1]['message']
        print('PASS embedded report citations and Ollama fallback',flush=True)
        twin=api('twin/'+job(api,'twin',{})+'/result')
        assert twin['losses'] and twin['convergence']['max_dx_over_stroke']<.05,twin['bank_note']
        print('PASS synthetic twin',twin['convergence'],flush=True)
        profile(url)
        from tools.m6.browser import exercise as guided
        from playwright.sync_api import sync_playwright
        shots.mkdir(parents=True,exist_ok=True)
        os.environ['M6_SCREENSHOTS']=str(shots)
        os.environ['VIBRASENSE_DATA_DIR']=str(temp/'controller')
        os.environ['NUMBA_CACHE_DIR']=str(temp/'test-cache')
        chrome=Path(os.environ['PROGRAMFILES'])/'Google/Chrome/Application/chrome.exe'
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=str(chrome),headless=True,
                args=['--disable-gpu-compositing','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            print('Chrome',browser.version)
            page=browser.new_page(service_workers='block')
            blocked=[]
            def local_only(route):
                if route.request.url.startswith(url+'/'):
                    route.continue_()
                else:
                    blocked.append(route.request.url)
                    route.abort()
            page.route(re.compile('^(?!'+re.escape(url)+'/).*'),local_only)
            page.on('pageerror',lambda exc: print('Page error',exc,flush=True))
            page.on('requestfailed',lambda r: print('Failed request',r.url,r.failure,flush=True))
            failures=[]
            def interrupt(route):
                failures.append(True)
                route.fulfill(status=503,json={'detail':'First status interrupted by release test'})
            page.route('**/api/status',interrupt,times=1)
            guided(page,url,SimpleNamespace(commands=[]))
            assert failures==[True]
            print('PASS automatic recovery from first status failure before Demo',flush=True)
            page.set_viewport_size(dict(width=1366,height=768))
            page.goto(url+'/web/twin.html')
            page.wait_for_function("()=>document.querySelector('#status').textContent && !document.querySelector('#run').disabled")
            assert page.locator('#csv').is_visible(),page.inner_text('#status')
            page.screenshot(path=shots/'simulation.png',full_page=True)
            page.click('#orbit')
            page.screenshot(path=shots/'orbit.png',full_page=True)
            assert not blocked,blocked
            browser.close()
            print('PASS local pages, simulation controls and zero external requests',flush=True)
        profile(url)
        backup=temp/'portable.zip'
        backup.write_bytes(raw('backup/full'))
    command=[ROOT/'Windows/VibraSense.exe','--restore',backup,'--data-dir',temp/'new copy']
    subprocess.run(command,check=True,timeout=45)
    assert (temp/'new copy/vibrasense.sqlite3').is_file()
    assert subprocess.run(command,timeout=45,capture_output=True).returncode==2
    print('PASS portable restore and existing destination protection')


def job(api,name,body):
    start=time.monotonic()
    ident=api(name,body)['id']
    while time.monotonic()-start<310:
        j=api(name+'/'+ident)
        if j['status']=='done':
            print('PASS',name,'seconds',round(time.monotonic()-start,3),flush=True)
            return ident
        if j['status'] not in ('running','queued'):
            raise RuntimeError(j)
        time.sleep(.3)
    raise TimeoutError(name)


if __name__=='__main__':
    assert not (ROOT/'.venv').exists(), 'Use a fresh extraction'
    assert ct.sizeof(ct.c_size_t)==8
    for k in list(os.environ):
        if k.startswith(('VIBRASENSE_','PYTHON','NUMBA_','VIRTUAL_ENV','CONDA_')):
            del os.environ[k]
    win=Path(os.environ['SystemRoot'])
    os.environ.update(PATH=str(win/'System32')+';'+str(win),VIBRASENSE_OFFLINE='1',
                      OPENBLAS_NUM_THREADS='1',NUMBA_NUM_THREADS='2',NO_PROXY='127.0.0.1')
    with tempfile.TemporaryDirectory(prefix='M7 isolated ') as tmp:
        exercise(Path(tmp),Path(sys.argv[1]),'--smoke' in sys.argv)
