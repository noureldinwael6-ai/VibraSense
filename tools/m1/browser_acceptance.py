"""Run the real served UI with a software-only serial instrument in a new disposable profile."""
import gc
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import zipfile

import uvicorn
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'studio'),str(ROOT/'studio/tests')]


def exercise(page, url, port):
    errors=[]
    page.on('pageerror',lambda err:errors.append(str(err)))
    page.on('dialog',lambda dialog:dialog.accept())
    page.set_default_timeout(60000)
    def act(name):
        return page.locator(f'[data-act="{name}"]:visible').first
    def click(name):
        act(name).click()
    def nav(name):
        page.locator(f'button.nav-link[data-page="{name}"]').first.click()
    def hold(action):
        page.fill('#hold-stretch','12')
        click(action)
    def release(fault=None):
        port.fault=fault
        click('set-equilibrium')
        hold('save-negative')
        click('return-zero')
        hold('save-stretch')
        click('start-capture')
    try:
        page.goto(url)
        page.locator('#device-button').click()
        page.locator('#connect-port').select_option('TEST_ONLY')
        click('do-connect')
        page.wait_for_selector('#connect-port',state='hidden')
        nav('test')
        for kind in ('air','blind','unknown','known'):
            page.select_option('#sample-mode',kind)
            page.wait_for_function("kind=>document.querySelector('#sample-mode')?.value===kind",arg=kind)
            assert page.locator('#reference-cp').count()==(kind=='known')
        print('PASS four mode forms and software connection',flush=True)
        page.fill('#sample-name','TEST ONLY - disposable reference')
        page.fill('#sample-density','998')
        page.fill('#density-uncertainty','1')
        page.fill('#reference-cp','1')
        page.fill('#reference-source','Synthetic QA only')
        page.select_option('#reference-mode','enhanced')
        click('create-sample')
        click('set-equilibrium')
        click('back-step')
        release('hold')
        act('cancel-capture').wait_for()
        page.reload()
        click('cancel-capture')
        act('next-release').wait_for()
        assert 'Stopped by operator' in page.inner_text('body')
        click('next-release')
        print('PASS back, active page reload, cancellation and retention',flush=True)
        release('clipping')
        act('next-release').wait_for()
        assert 'Retry' in act('next-release').inner_text()
        click('next-release')
        release('interrupted')
        act('recover-capture').wait_for()
        port.fault=None
        click('recover-capture')
        act('next-release').wait_for()
        assert 'Next release' in act('next-release').inner_text()
        click('replay-trial')
        page.wait_for_selector('#replay-raw')
        page.wait_for_selector('#replay-derived')
        page.keyboard.press('Escape')
        print('PASS rejected strong-field trial, interrupted GET, recovery and separate raw and processed plots',flush=True)
        page.reload()
        nav('history')
        click('resume-experiment')
        for i in range(4):
            release()
            if i<3:
                click('next-release')
        click('show-experiment')
        with page.expect_download() as download:
            click('export-focused')
        with zipfile.ZipFile(download.value.path()) as archive:
            assert archive.testzip() is None
            summary=json.loads(archive.read('experiment_summary.json'))
            assert summary['complete'] and summary['accepted']==5 and summary['attempts']==7
            paths=set(archive.namelist())
            assert {n for n in paths if n.endswith('/raw.csv') and not n.startswith('transfers/')}=={
                t['id']+'/raw.csv' for t in summary['trials']}
            assert sum(n.startswith('transfers/') and n.endswith('/raw.csv') for n in paths)==7
            assert any(n.endswith('raw_partial.csv') for n in archive.namelist())
        print('PASS resume, 5 accepted + 2 rejected, exported ZIP and partial data',flush=True)
        click('replay-water')
        page.wait_for_selector('#replay-raw')
        page.keyboard.press('Escape')
        page.locator('#device-button').click()
        click('do-disconnect')
        page.wait_for_selector('#connect-port',state='hidden')
        assert not errors, errors
        assert len(port.threads)==1
        print('PASS recorded water replay, disconnect, one serial thread and no page errors')
    except Exception:
        try:
            print(page.inner_text('body',timeout=3000)[-1100:],port.commands[-5:],errors)
        except Exception as diagnostic:
            print('No body available',str(diagnostic)[:180],errors)
        raise


def run(home):
    os.environ['VIBRASENSE_DATA_DIR']=str(home)
    os.environ['NUMBA_CACHE_DIR']=str(home/'numba')
    from m1_port import BufferedPort
    from app import device, storage
    port=BufferedPort()
    assert Path(storage.HOME).resolve()==home.resolve()
    def connect(name):
        assert name=='TEST_ONLY'
        return port
    device.open_port=connect
    device.ports=lambda:[('TEST_ONLY','Software only')]
    from app.server import app
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=0,log_level='error'))
    worker=threading.Thread(target=server.run,daemon=True)
    worker.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        url='http://127.0.0.1:'+str(server.servers[0].sockets[0].getsockname()[1])
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu-compositing'])
            print('Chrome',browser.version,'synthetic VS5.1 responses on loopback only',flush=True)
            try:
                exercise(browser.new_page(viewport={'width':1440,'height':960}),url,port)
            finally:
                browser.close()
    finally:
        server.should_exit=True
        worker.join(timeout=5)
        gc.collect()


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='vibrasense-m1-') as temp:
        run(Path(temp))
