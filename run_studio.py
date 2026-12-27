"""Launch the independent Codex workspace with a dedicated data directory."""
import argparse
import logging
from logging.handlers import RotatingFileHandler
import multiprocessing
import os
import sys
from pathlib import Path


def offline_only(event, args):
    """Keep Studio's own health probe available, including in a frozen worker."""
    if event in ('socket.connect', 'socket.sendto', 'socket.getaddrinfo'):
        host, port = args[:2] if event == 'socket.getaddrinfo' else args[1][:2]
        if host != '127.0.0.1' or str(port) == '11434':
            raise PermissionError('Offline mode blocks external and Ollama connections.')


def main():
    multiprocessing.freeze_support()
    frozen = getattr(sys, 'frozen', False)
    root = Path(sys.executable if frozen else __file__).resolve().parent
    if not frozen:
        sys.path.insert(0, str(root / "studio"))
    if frozen and sys.argv[1:] == ['--analysis-worker']:
        if os.environ.get('VIBRASENSE_OFFLINE') == '1':
            sys.addaudithook(offline_only)
        from app.m2.worker import main as analyze
        return analyze()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use embedded evidence only and block outbound connections")
    parser.add_argument("--restore", type=Path, help="Verify and restore a backup to a new --data-dir, then exit")
    parser.add_argument("--data-dir", type=Path, help="Directory for this copy's database, recordings and cache")
    parser.add_argument("--no-browser", action="store_true", help="Print the local URL without opening a tab")
    args = parser.parse_args()
    user_root = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share"))
    directory = Path(args.data_dir or os.environ.get("VIBRASENSE_CODEX_DATA_DIR") or
                     user_root / "VibraSenseCodex").expanduser().resolve()
    installation = root.parent if frozen and (root.parent/'run_studio.py').is_file() else root
    if directory.is_relative_to((user_root / "VibraSenseStudio7").resolve()) or directory.is_relative_to(installation):
        parser.error("Choose a user-data folder outside the original Studio profile and this installation.")
    if (directory / "telemetry.sqlite3").exists():
        parser.error("This directory contains a legacy telemetry database. Choose a new directory.")
    if args.restore:
        if not args.data_dir:
            parser.error("Restoring requires --data-dir with a new directory.")
        from tools.restore_studio import restore
        import zipfile
        import sqlite3
        try:
            print("Verified and restored to",restore(args.restore,directory))
        except (OSError,ValueError,KeyError,sqlite3.Error,zipfile.BadZipFile) as exc:
            print("Restore failed.",exc,file=sys.stderr)
            return 2
        return 0
    if os.environ.get('VIBRASENSE_RESEARCH_DIR'):
        os.environ['VIBRASENSE_RESEARCH_DIR']=str(Path(os.environ['VIBRASENSE_RESEARCH_DIR']).resolve())
    os.environ["VIBRASENSE_DATA_DIR"] = str(directory)
    if args.no_browser:
        os.environ["VIBRASENSE_NO_BROWSER"] = "1"
    if args.offline or os.environ.get('VIBRASENSE_OFFLINE') == '1':
        os.environ['VIBRASENSE_OFFLINE']='1'
        sys.addaudithook(offline_only)
    os.environ.update(NUMBA_NUM_THREADS='2', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1',
                      OMP_NUM_THREADS='2', NUMBA_CACHE_DIR=str(directory/'numba_cache'))
    log = directory/'logs'/'startup.log'
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s',
                            handlers=[RotatingFileHandler(log, maxBytes=524288, backupCount=2, encoding='utf8')])
    except OSError as exc:
        print('Cannot write startup log. Choose a writable --data-dir outside the installation.', exc, file=sys.stderr)
        return 2
    print('Startup log:', log, flush=True)
    logging.info('Starting M7 Windows portable=%s offline=%s', frozen, os.environ.get('VIBRASENSE_OFFLINE')=='1')
    try:
        from start import main as start
        code = start()
        logging.info('Studio exit code %s', code)
        return code
    except Exception as exc:
        logging.exception('Startup failed')
        print('Cannot start Studio.', exc, 'See', log, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
