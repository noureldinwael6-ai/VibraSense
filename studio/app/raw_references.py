"""Read-only raw evidence and append-only post-seal reference choices."""
from contextlib import closing
import csv
from datetime import datetime, timezone
import hashlib
import json
import sqlite3

from . import magnetic, raw_recording as raw, reference_analysis as analysis


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _sealed(folder, boot, rid):
    meta = raw.verify(folder)
    if ((meta.get('boot_id'), meta.get('recording_id')) != (boot, rid)
            or not meta.get('transfer_complete') or not meta.get('events_sha256')):
        raise ValueError('A matching sealed recording with an event ledger is required.')
    return meta, raw.file_hash(folder/'metadata.json')


def _revisions(folder, seal, new=None, *, release=False):
    """Never write the journal or a sealed file. Bind each revision to its source."""
    path = folder/('release_choices.sqlite3' if release else 'reference_choices.sqlite3')
    if new is None and not path.exists():
        return []
    mode = 'ro' if new is None else 'rwc'
    with closing(sqlite3.connect(path.as_uri()+'?mode='+mode, uri=True)) as db, db:
        if new is not None:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS choices(seq INTEGER PRIMARY KEY, body TEXT, sha TEXT);
                CREATE TRIGGER IF NOT EXISTS keep_choices BEFORE DELETE ON choices
                    BEGIN SELECT RAISE(ABORT,'immutable reference'); END;
                CREATE TRIGGER IF NOT EXISTS freeze_choices BEFORE UPDATE ON choices
                    BEGIN SELECT RAISE(ABORT,'immutable reference'); END;
            """)
            db.execute('BEGIN IMMEDIATE')
        result = []
        for body, digest in db.execute('SELECT body,sha FROM choices ORDER BY seq'):
            if _digest(body) != digest:
                raise ValueError('Review choice checksum failed.')
            choice = json.loads(body)
            if choice['source_sha256'] != seal:
                raise ValueError('Review choice belongs to different evidence.')
            result.append(choice)
        if new is not None:
            body = json.dumps(new, sort_keys=True, allow_nan=False)
            db.execute('INSERT INTO choices(body,sha) VALUES(?,?)', (body, _digest(body)))
        return result


def reselect(boot, rid, request):
    folder = raw.directory(boot, rid)
    meta, seal = _sealed(folder, boot, rid)
    if request.get('source_sha256') != seal:
        raise ValueError('Recording changed. Reopen reference review.')
    opts = request['reference']
    if not isinstance(opts, dict) or not {'start','stop'} <= opts.keys():
        raise ValueError('Select an explicit interval.')
    selection = raw.reference_interval(request['label'], opts, meta['rows'])
    selection.update(boot_id=boot, recording_id=rid, utc=datetime.now(timezone.utc).isoformat(),
                     source_sha256=seal)
    try:
        _revisions(folder, seal, selection)
    except sqlite3.Error as exc:
        raise ValueError('Could not save the reference choice. Preserve the existing history.') from exc
    return selection


def _preview(choices, total, start, stop):
    if start is None and stop is None:
        if choices and choices[-1]['stop'] > choices[-1]['start']:
            return choices[-1]['start'], choices[-1]['stop']
        return max(0, total-100), total
    if start is None or stop is None or not 0 <= start < stop <= total or stop-start > 500:
        raise ValueError('Preview 1 to 500 committed rows in order.')
    return start, stop


def _ranges(choices, total, preview, boot, rid):
    needed = set(range(*preview))
    for item in choices:
        a, b = item['start'], item['stop']
        if ((item['boot_id'], item['recording_id']) != (boot, rid)
                or not 0 <= a <= b <= total or b-a > 500):
            raise ValueError('Invalid reference source or interval.')
        needed.update(range(a, b))
    return needed


def _archive(folder, boot, rid, start, stop, *, trace=None):
    meta, seal = _sealed(folder, boot, rid)
    with (folder/'events.jsonl').open(encoding='utf8') as f:
        marks = [e for e in map(json.loads, f) if e.get('kind')=='operator']
    choices = [e['reference'] for e in marks if 'reference' in e]
    choices.extend(_revisions(folder, seal))
    total = meta['rows']
    if trace is not None:
        trace.begin(meta, marks)
    preview = _preview(choices, total, start, stop)
    needed = _ranges(choices, total, preview, boot, rid)
    samples = read_samples(folder,total,needed,trace)
    return total, choices, samples, preview, meta['configuration'], seal


def read_samples(folder,total,needed,trace):
    """Read verified source rows in order, including fault and timing information."""
    samples = {}
    with (folder/'raw.csv').open(encoding='utf8', newline='') as stream:
        count = 0
        for i, row in enumerate(csv.DictReader(stream)):
            if i>=total or int(row['index']) != i:
                raise ValueError('Archive sequence mismatch.')
            count += 1
            if i in needed or trace is not None:
                xyz = tuple(int(row[k]) for k in ('bx','by','bz')) if row['fresh_xyz']=='1' else None
                if trace is not None:
                    trace.observe(i, int(row['t_us_unwrapped']), xyz, row['qmc_status'], row['flags'], row['timing'])
                if i in needed:
                    samples[i] = (int(row['micros_u32']), xyz, row['flags'].split('|') if row['flags'] else [])
        if count != total:
            raise ValueError('Archive row count mismatch.')
    return samples


def _journal(folder, boot, rid, start, stop):
    uri = (folder/'journal.sqlite3').as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        # Snapshot only the marks and boundary. Release before packet decoding and estimation.
        db.execute('BEGIN')
        if db.execute('SELECT boot,rid FROM origin WHERE singleton=1').fetchone() != (boot,rid):
            raise ValueError('Journal identity mismatch.')
        settings = db.execute('SELECT value,digest FROM settings WHERE singleton=1').fetchone()
        events = db.execute("SELECT detail FROM events WHERE kind='operator' ORDER BY rowid").fetchall()
        last = db.execute('SELECT start,length(payload) FROM packets ORDER BY start DESC LIMIT 1').fetchone()
        db.commit()
        if settings and _digest(settings[0]) != settings[1]:
            raise ValueError('Recording configuration checksum failed.')
        config = json.loads(settings[0]) if settings else None
        codec = raw.EVIDENCE if settings else raw.SAMPLE
        total = last[0]+last[1]//codec.size if last else 0
        choices = [e['reference'] for body, in events if 'reference' in (e := json.loads(body))]
        preview = _preview(choices, total, start, stop)
        needed = _ranges(choices, total, preview, boot, rid)
        samples = {}
        # The plateau screen can depend on motion before the selected interval.
        # Replay the frozen prefix just as export does. Release each read lock
        # before decoding and retain only requested rows.
        plateau = magnetic.Plateau()
        previous, cursor, end = None, 0, max(needed,default=-1)+1
        while cursor < end:
            packets = db.execute('SELECT start,payload,sha FROM packets WHERE start>=? AND start<? '
                                 'ORDER BY start LIMIT 64', (cursor,end)).fetchall()
            if not packets:
                raise ValueError('Missing observations in reference interval.')
            for base,data,digest in packets:
                if (base != cursor or not 0 < len(data) <= raw.BLOCK*codec.size or len(data)%codec.size
                        or hashlib.sha256(data).hexdigest() != digest):
                    raise ValueError('Journal packet failed verification.')
                for i,row in enumerate(codec.iter_unpack(data),base):
                    if previous is not None and not 0 < ((row[0]-previous)&0xffffffff) <= 15000:
                        plateau.reset()
                    previous = row[0]
                    info = magnetic.describe(row, config)
                    if plateau.observe(info):
                        info['flags'].append('POSSIBLE_NONLINEARITY')
                    if i in needed:
                        samples[i] = (row[0], info['axes'] if info['fresh'] else None, info['flags'])
                cursor += len(data)//codec.size
        if samples.keys() != needed:
            raise ValueError('Missing observations in reference interval.')
    return total, choices, samples, preview, config, None


def review(boot, rid, start=None, stop=None, *, sealed_trace=None):
    folder = raw.directory(boot, rid)
    try:
        if sealed_trace is not None or (folder/'metadata.json').exists():
            snapshot = _archive(folder, boot, rid, start, stop, trace=sealed_trace)
        else:
            snapshot = _journal(folder, boot, rid, start, stop)
        total, choices, samples, preview, config, seal = snapshot
    except sqlite3.Error as exc:
        raise ValueError('Cannot read reference history. Preserve the recording for recovery.') from exc
    results = [analysis.estimate(s, [samples[i] for i in range(s['start'],s['stop'])], config)
               for s in choices]
    return dict(boot_id=boot, recording_id=rid, rows=total, source_sha256=seal,
                references=results, equilibrium_id=analysis.compare(results),
                preview_start=preview[0], preview=[samples[i] for i in range(*preview)],
                method='M8.2A-1', qualified=False)
