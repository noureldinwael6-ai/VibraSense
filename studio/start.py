"""Cross-platform local-only VibraSense launcher.

This app never uploads firmware or uses a remote cloud service.
The browser connects to the local Python process on 127.0.0.1 only.
"""
from __future__ import annotations
import multiprocessing
import logging
import os
import socket
import sys
import threading
import time
import http.client
import webbrowser
import pathlib


def choose_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]




def acquire_instance_lock(data_directory):
    """Prevent two VibraSense processes editing the same database and competing for COM."""
    data_directory.mkdir(parents=True,exist_ok=True)
    lockfile=data_directory/'instance.lock'
    handle=open(lockfile,'a+b')
    try:
        if handle.seek(0,2)==0:
            handle.write(b'0');handle.flush()
        handle.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except (OSError,ImportError):
        handle.close()
        raise RuntimeError('VibraSense is already running, or the single-instance lock cannot be acquired. Close the other window before starting a second copy.')
    return handle


def main():
    multiprocessing.freeze_support()
    root = pathlib.Path(getattr(sys,'_MEIPASS',pathlib.Path(__file__).resolve().parent))
    if getattr(sys,'frozen',False):
        os.chdir(root)
    # All compiled caches and the process lock live in writable user storage.
    from app.storage import home
    data_directory=home()
    cache=data_directory/'numba_cache';cache.mkdir(parents=True,exist_ok=True)
    os.environ.setdefault('NUMBA_CACHE_DIR',str(cache))
    try:
        instance_lock=acquire_instance_lock(data_directory)
    except RuntimeError as exc:
        print(str(exc),file=sys.stderr)
        return 1
    try:
        import uvicorn
        from app.server import app
    except ImportError as exc:
        instance_lock.close()
        print('Missing local dependency:',exc,file=sys.stderr)
        print('Run Start VibraSense.bat on Windows to install the application dependencies.',file=sys.stderr)
        return 2
    try:
        port=choose_port()
    except OSError as exc:
        instance_lock.close()
        raise RuntimeError('Unable to allocate a loopback port. Check local firewall permissions.') from exc
    url=f'http://127.0.0.1:{port}'
    config=uvicorn.Config(app,host='127.0.0.1',port=port,log_level='warning',access_log=False)
    server=uvicorn.Server(config)
    thread=threading.Thread(target=server.run,name='VibraSense-local-server',daemon=True)
    thread.start()
    ready=False
    for _ in range(80):
        if not thread.is_alive():break
        local=http.client.HTTPConnection('127.0.0.1', port, timeout=.3)
        try:
            local.request('GET', '/api/health')
            with local.getresponse() as response:
                if response.status==200:ready=True;break
        except (OSError,http.client.HTTPException):time.sleep(.15)
        finally:
            local.close()
    if not ready:
        logging.error('Server failed readiness on loopback port %s', port)
        print('VibraSense could not open its local port. Check firewall settings and the startup log.',file=sys.stderr)
        server.should_exit=True
        instance_lock.close()
        return 1
    logging.info('Ready on loopback port %s', port)
    print('\nVibraSense Studio 7.1 is running locally:',url,flush=True)
    print('Measurements are saved in your user-data directory, not inside the application folder.')
    print('Close this terminal or press Ctrl+C to stop. Do not unplug the ESP32 during raw-data transfer.\n')
    if os.environ.get("VIBRASENSE_NO_BROWSER") not in ("1","true","TRUE"):
        try:webbrowser.open_new_tab(url)
        except Exception:pass
    try:
        while thread.is_alive():thread.join(.35)
    except KeyboardInterrupt:
        print('Closing VibraSense...')
        server.should_exit=True;thread.join(timeout=7)
    instance_lock.close()
    return 0


if __name__=='__main__':
    raise SystemExit(main())
