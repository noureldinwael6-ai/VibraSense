"""Build the packaged text-only search database once, from the M0 report inventory."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'studio' / 'app' / 'm5' / 'references.sqlite'


def sections(path):
    if path.suffix == '.pdf':
        for page, obj in enumerate(PdfReader(path).pages, 1):
            yield f'Page {page}', obj.extract_text()
    else:
        for section in re.split(r'(?m)(?=^#{1,4} )', path.read_text(encoding='utf-8')):
            if section.strip():
                yield section.splitlines()[0].lstrip('# '), section


def build(db):
    inventory = ROOT / 'evidence/m0/source_manifest.jsonl'
    with inventory.open(encoding='utf-8') as stream:
        manifest = {r['path']: r['sha256'] for line in stream if 'Files and pdfs/' in line
                    for r in [json.loads(line)]}
    names = json.loads((ROOT / 'evidence/m0/pdf_index.json').read_bytes())
    sources = [ROOT.parent / 'Files and pdfs' / r['file'] for r in names]
    sources.extend(ROOT / 'studio/docs' / name for name in ('M3_CALIBRATION.md', 'HARDWARE_CHECKLIST.md'))
    db.execute('CREATE TABLE sources(id TEXT PRIMARY KEY, name TEXT, sha256 TEXT)')
    db.execute('CREATE VIRTUAL TABLE passages USING fts5(source UNINDEXED, section UNINDEXED, body)')
    for path in sources:
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if path.suffix == '.pdf' and digest != manifest['Files and pdfs/' + path.name]:
            raise ValueError('Source differs from M0: ' + path.name)
        key = digest[:16]
        db.execute('INSERT INTO sources VALUES(?,?,?)', (key, path.name, digest))
        count = 0
        for section, text in sections(path):
            words = ' '.join(text.split()).split(' ')
            for start in range(0, len(words), 160):
                body = ' '.join(words[start:start+175])
                if body.strip():
                    db.execute('INSERT INTO passages VALUES(?,?,?)', (key, section, body))
                    count += 1
        print(path.name, count, 'passages', flush=True)
    db.execute("INSERT INTO passages(passages) VALUES('optimize')")
    db.commit()
    print('Total', db.execute('SELECT count(*) FROM passages').fetchone()[0])


if __name__ == '__main__':
    OUTPUT.parent.mkdir(exist_ok=True)
    if OUTPUT.exists():
        raise SystemExit('Frozen reference index already exists.')
    with tempfile.TemporaryDirectory(dir=OUTPUT.parent) as folder:
        staging = Path(folder) / 'index.sqlite'
        connection = sqlite3.connect(staging)
        try:
            build(connection)
        finally:
            connection.close()
        staging.rename(OUTPUT)
