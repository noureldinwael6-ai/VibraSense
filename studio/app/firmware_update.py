"""Fixed image update for the ESP32 Dev Module only. No work on import."""
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from . import storage
from .device import DEVICE, DeviceManager, serialized

ROOT=Path(sys.executable).resolve().parents[1]/'Firmware' if getattr(sys,'frozen',False) else None
PINS={'target.json':'f5d1b7d7b38cf8a6aefe67d53d4f615e65ddb211370fc4382cfdc54a4a19e312',
      'checks/VibraSense7.ino.partitions.bin':'148b959cbff1c38aa8e1d5c0ba9d612c54997b945e56a63f41223eef650653a1',
      'checks/boot_app0.bin':'f94c5d786a7a8fab06ac5d10e33bf37711a6697636dc037559ea19cc410a17f0',
      'checks/VibraSense7.ino.bootloader.bin':'47bbbfca119fe87190f63a67af9d85adff6433bcf3812ec92a9b9c9416a53ad1'}
BOARD='esp32:esp32:esp32'
START,END,SIZE=0x10000,0x150000,4194304
LOCK=threading.Lock()
cancelled=threading.Event()
pending=None
progress='No update requested.'
writing=False


def check(ok,why):
    if not ok:raise ValueError(why)


def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def assets():
    check(ROOT is not None and ROOT.is_dir(),'Open the portable Windows release for firmware updates.')
    for name,expected in PINS.items():
        check(digest(ROOT/name)==expected,'Incorrect firmware package. Extract a fresh verified copy.')
    data=json.loads((ROOT/'target.json').read_bytes())
    image,=data['images']
    tool,app=ROOT/data['uploader'],ROOT/image['path']
    check(digest(tool)==data['uploader_sha256'] and digest(app)==image['sha256'],'Uploader or image checksum failed.')
    check(data['fqbn']==BOARD and data['flash_bytes']==SIZE and image['offset']==START
          and 0<app.stat().st_size<=END-START,'Image outside app0.')
    return tool,app,data


def dry_run():
    _,app,data=assets()
    return dict(board=BOARD,firmware=data['firmware_version'],bytes=app.stat().st_size,offset=START,
                sha256=data['images'][0]['sha256'],hardware_checked=False,uploaded=False)


def layout(raw):
    check(len(raw)==END,'Incomplete device backup.')
    for offset,name in [(0x1000,'VibraSense7.ino.bootloader.bin'),(0x8000,'VibraSense7.ino.partitions.bin'),
                        (0xe000,'boot_app0.bin')]:
        reference=(ROOT/'checks'/name).read_bytes()
        check(raw[offset:offset+len(reference)]==reference,'Bootloader, partition or OTA layout differs. Use manual review.')
    check(raw[START]==0xe9,'No recognizable application at app0.')


def run_tool(tool,port,*args):
    cmd=[str(tool),'--chip','esp32','--port',port,'--baud','460800',*map(str,args)]
    try:
        p=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                         cwd=tool.parent,timeout=210,creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('Uploader timed out. Check power and USB before retrying.') from exc
    output=p.stdout.decode('utf-8','replace')
    check(p.returncode==0,'Uploader failed. '+output[-400:])
    return output


def identify(text):
    mac=re.search(r'(?im)^\s*MAC:\s*([\da-f]{2}(?::[\da-f]{2}){5})\b',text)
    check(mac and re.search(r'(?i)flash size:\s*4\s*MB\b',text),'Expected an ESP32 with 4 MB flash and a readable MAC.')
    return mac[1].lower()


def idle(host,port):
    check(re.fullmatch(r'COM[1-9][0-9]*',port) and host.link and host.port==port and not host.demo,
          'Connect the selected physical ESP32 through Studio first.')
    check(not host.busy and not host.refs and not host.raw_pending,'Finish recording, transfer and reference steps first.')
    state=host._read_status(verify=True)
    check(state['state']=='IDLE' and state['count']==0 and not host.raw_pending and not state['temp_pending']
          and not state['eq'] and not state['stretch'],'Protect the pending buffer or hold. Finish review and backup first.')
    check(host.identity.get('boot_id') and host.identity.get('firmware')=='5.1' and state['sensor_ok'],
          'A verified VS5.1 board with a working sensor is required.')
    return host.identity['boot_id']


def handshake(host,port,updated):
    DeviceManager.connect.__wrapped__(host,port)
    check(host.identity.get('firmware')=='5.1' and host.identity.get('boot_id') and not host.status_failures,
          'No fresh VS5.1 handshake. Reconnect and check the board.')
    if updated:
        check({'HOLD2','MOTION1'} <= set(host.identity['capabilities']) and host.last_status['sensor_ok'],
              'Updated MOTION1 + HOLD2 handshake or sensor check failed. Inspect before use.')


def stop():
    global pending
    with LOCK:
        check(not writing,'Write already committed. Keep power connected.')
        cancelled.set()
        pending=None
    return {'cancelled':True}


@serialized
def update(host,port,token=None):
    global progress,pending,writing
    with LOCK:
        prior,pending=pending,None
        cancelled.clear()
    if token is not None:
        check(prior and prior['port']==port and secrets.compare_digest(token,prior['token']) and
              time.monotonic()<prior['expires'],'Review expired. Inspect the board again.')
    tool,app,data=assets()
    boot=idle(host,port)
    if token is not None:check(prior['boot']==boot,'Device restarted. Inspect again.')
    host.busy_now=True
    try:
        progress='Backing up the Studio profile.'
        archive=storage.backup_all()
        check(archive.is_file() and archive.stat().st_size>0,'Profile backup failed.')
        check(not cancelled.is_set(),'Cancelled before reset.')
        host._close()
        progress='Checking ESP32 identity and flash size.'
        mac=identify(run_tool(tool,port,'flash-id'))
        if token is not None:check(prior['mac']==mac,'Device changed. No write.')
        progress='Reading and preserving boot layout, protected partitions and app0.'
        backup=archive.parent/('esp32-'+secrets.token_hex(10)+'.bin')
        run_tool(tool,port,'read-flash','0',hex(END),backup)
        layout(backup.read_bytes())
        check(not cancelled.is_set(),'Cancelled. No write. Reconnect before retrying.')
        if token is None:
            handshake(host,port,False)
            with LOCK:
                check(not cancelled.is_set(),'Review cancelled.')
                pending=dict(port=port,token=secrets.token_urlsafe(24),mac=mac,boot=host.identity['boot_id'],
                             backup_hash=hashlib.sha256(backup.read_bytes()[START:]).hexdigest(),expires=time.monotonic()+180)
                progress='Backups verified. Review the device before writing.'
                return dict(port=port,mac=mac,token=pending['token'],backup=backup.name,**dry_run())
        check(hashlib.sha256(backup.read_bytes()[START:]).hexdigest()==prior['backup_hash'],'Changed flash.')
        check(identify(run_tool(tool,port,'flash-id'))==mac,'ESP32 changed. No write.')
        assets()
        with LOCK:
            check(not cancelled.is_set(),'Cancelled before writing. Reconnect to retry.')
            writing=True
        progress='Writing only app0. Keep USB connected.'
        run_tool(tool,port,'write-flash',hex(START),app)
        progress='Checking the new VS5.1 MOTION1 + HOLD2 handshake.'
        handshake(host,port,True)
        progress='Firmware handshake verified. Recheck equilibrium and sensor response.'
        return dict(uploaded=True,port=port,version=data['firmware_version'])
    except Exception as exc:
        progress='Stopped. '+str(exc)[:330]
        raise
    finally:
        with LOCK:writing=False
        host.busy_now=False
