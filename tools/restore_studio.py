"""Restore a Studio 7.1 full backup to a NEW data directory. Original snapshot stays immutable."""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import uuid
import zipfile
from contextlib import closing
from pathlib import Path, PureWindowsPath


def restore(archive, destination):
    dest = Path(destination).expanduser().resolve()
    if dest.exists():
        raise FileExistsError(f"Choose a new directory: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".studio-restore-") as temp:
        stage = Path(temp) / "data"
        stage.mkdir()
        with zipfile.ZipFile(archive) as z:
            infos = z.infolist()
            names = [i.filename for i in infos]
            dbname = "database/vibrasense.sqlite3"
            manifest = "backup_manifest.json"
            if (len(infos) > 100000 or sum(i.file_size for i in infos) > min(8*1024**3,shutil.disk_usage(stage).free)
                    or len(set(n.casefold() for n in names)) != len(names)
                    or manifest not in names or dbname not in names or z.getinfo(manifest).file_size > 16*1024**2):
                raise ValueError("Unexpected Studio backup layout or size")
            listing = json.loads(z.read(manifest))
            hashes = {r["path"]: r["sha256"] for r in listing["entries"]}
            if set(hashes) != set(names) - {manifest} or len(hashes) != len(listing["entries"]):
                raise ValueError("Backup manifest membership mismatch")
            for i in infos:
                n = i.filename
                if n == manifest:
                    continue
                p = PureWindowsPath(n)
                if (not (n == dbname or n.startswith(("experiments/","replay_analysis/"))) or p.drive or p.root or "\\" in n
                        or any(c in (".","..","") or ":" in c or c.endswith(("."," ")) or
                               PureWindowsPath(c).is_reserved() for c in n.split("/"))
                        or stat.S_ISLNK(i.external_attr >> 16)):
                    raise ValueError("Unexpected archive path")
                target = stage / ("vibrasense.sqlite3" if n == dbname else n)
                target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(i) as src, target.open("xb") as out:
                    shutil.copyfileobj(src,out)
                with target.open("rb") as f:
                    if hashlib.file_digest(f,"sha256").hexdigest() != hashes[n]:
                        raise ValueError(f"Backup checksum failed: {n}")
        with closing(sqlite3.connect(stage / "vibrasense.sqlite3")) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Backup database failed consistency checks")
            for tid, eid in db.execute("SELECT id,experiment_id FROM trials").fetchall():
                if any(str(uuid.UUID(x)) != x for x in (eid,tid)):
                    raise ValueError("Unexpected trial or experiment ID")
                rel = Path("experiments") / eid / tid
                if not all((stage / rel / n).is_file() for n in ("raw.csv", "metadata.json","features.json","analysis.json")):
                    raise ValueError(f"Incomplete trial {tid}")
                db.execute("UPDATE trials SET folder=? WHERE id=?", (str(dest / rel),tid))
        if dest.exists():
            raise FileExistsError(dest)
        os.rename(stage,dest)
    return dest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("new_directory",type=Path)
    a=p.parse_args()
    print(restore(a.archive,a.new_directory))
