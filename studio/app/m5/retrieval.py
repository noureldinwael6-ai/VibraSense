"""Read-only retrieval from the packaged, content-addressed M0 report selection."""
from contextlib import closing
from functools import lru_cache
import hashlib
from pathlib import Path
import re
import sqlite3

INDEX = Path(__file__).with_name('references.sqlite')
SHA256 = '92371e5a793edab3f0e858d797b6218d6fe331c3fa3ec452d5f0e8d751bbebc5'
STOP = set('why was the and how can for this that what with about from next should which explain result trial'.split())


@lru_cache(maxsize=1)
def verified(size, modified):
    with INDEX.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == SHA256


def retrieve_reference(question):
    terms = list(dict.fromkeys(t for t in re.findall(r'[\w]{3,32}', question.casefold()) if t not in STOP))
    if not terms:
        return []
    query = ' OR '.join(f'"{word}"' for word in terms[:8])
    stat = INDEX.stat()
    if not verified(stat.st_size, stat.st_mtime_ns):
        raise ValueError('Reference index integrity check failed.')
    sql = """SELECT s.id,s.name,s.sha256,p.section,snippet(passages,2,'','',' … ',36)
             FROM passages p JOIN sources s ON s.id=p.source
             WHERE passages MATCH ? ORDER BY rank LIMIT 12"""
    out = []
    with closing(sqlite3.connect(INDEX.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        for ident, name, digest, section, excerpt in db.execute(sql, (query,)):
            if any(r['excerpt'] == excerpt[:300] or r['id'] == ident for r in out):
                continue
            out.append(dict(id=ident, name=name, sha256=digest, section=section, excerpt=excerpt[:300]))
            if len(out) == 2:
                break
    return out
