"""Source-bound release review. Analysis reads only verified sealed observations."""
from datetime import datetime, timezone
import sqlite3
import uuid

import numpy as np

from . import raw_recording as raw, raw_references, release_analysis


class _Trace:
    def begin(self, meta, marks):
        self.meta = meta
        self.marks = marks
        self.status = np.full(meta['rows'],-1,dtype=np.int16)
        self.manual = [dict(utc=m['utc'], committed_rows=m['committed_rows'],
                            preceding_tick_us=m['preceding_tick_us']) for m in marks if m['label']=='RELEASE']
        self.us = np.empty(meta['rows'], dtype=np.int64)
        self.x = np.full((meta['rows'], 3), np.nan)
        self.flags = [''] * meta['rows']

    def observe(self, index, tick, xyz, status, flags, timing):
        self.us[index] = tick
        self.flags[index] = '|'.join(filter(None,(flags,timing)))
        if status:
            self.status[index] = int(status)
        if xyz is not None:
            self.x[index] = xyz


def _history(folder, seal, choice=None):
    try:
        return raw_references._revisions(folder, seal, choice, release=True)
    except sqlite3.Error as exc:
        raise ValueError('Release history unavailable. Preserve the recording and local revisions.') from exc


def _check(row, n):
    if type(row) is not int or not 0 <= row < n:
        raise ValueError('Choose an observed row within this recording.')


def correct(boot, rid, request):
    folder = raw.directory(boot,rid)
    meta, seal = raw_references._sealed(folder,boot,rid)
    if request.get('source_sha256') != seal:
        raise ValueError('Source changed. Reopen release review.')
    row = request['row']
    if row is not None:
        _check(row,meta['rows'])
    choice = dict(id=uuid.uuid4().hex, utc=datetime.now(timezone.utc).isoformat(),
                  source_sha256=seal, boot_id=boot, recording_id=rid, row=row)
    _history(folder,seal,choice)
    return choice


def evidence(boot, rid, focus=None):
    trace = _Trace()
    refs = raw_references.review(boot,rid,sealed_trace=trace)
    n, seal = refs['rows'], refs['source_sha256']
    choices = _history(raw.directory(boot,rid),seal)
    for item in choices:
        if (item['boot_id'],item['recording_id']) != (boot,rid):
            raise ValueError('Release choice belongs to a different recording.')
        if item['row'] is not None:
            _check(item['row'],n)
    config = trace.meta['configuration']
    if config is not None and config.get('configuration_matches') is not True:
        auto = dict(status='unresolved', candidates=[], reason='Recording settings failed verification.')
    else:
        auto = release_analysis.detect(trace.x, trace.us, refs['references'], refs['equilibrium_id'])
    # A manual mark is a lower bound on PC admission, never a measured release.
    row, source = None, 'unresolved'
    if choices:
        row, source = choices[-1]['row'], 'reviewed'
    elif auto['status']=='suggested':
        row, source = auto['candidates'][0]['row'], 'automatic'
    if focus is not None:
        _check(focus,n)
    elif row is not None:
        focus = row
    elif auto['candidates']:
        focus = auto['candidates'][0]['row']
    elif trace.manual and trace.manual[-1]['committed_rows']:
        focus = min(n-1, trace.manual[-1]['committed_rows']-1)
    elif n:
        focus = n//2

    plan = trace.meta.get('capture_plan',{}).get('plan')
    window = None
    if row is not None and plan:
        window = release_analysis.interval(trace.us,row,plan['pre_s'],plan['post_s'])
        valid = np.isfinite(trace.x[window['start']:window['stop']]).all(axis=1)
        window['invalid_rows'] = int((~valid).sum())
    start = max(0,min((focus or 0)-150,n-301))
    preview = [(int(trace.us[i]) & 0xffffffff,
                trace.x[i].tolist() if np.isfinite(trace.x[i]).all() else None)
               for i in range(start,min(start+301,n))]
    report = dict(method='M8.2B-1', boot_id=boot, recording_id=rid, rows=n, source_sha256=seal,
                automatic=auto, manual=trace.manual, revisions=choices, plan=plan, window=window,
                selected_row=row, selected_source=source, focus=focus, preview_start=start,
                preview=preview, qualified=False, settings_known=config is not None)
    return trace,refs,report


def review(boot, rid, focus=None, *, workflow=False):
    trace,refs,report=evidence(boot,rid,focus)
    if workflow:
        from . import recording_workflow
        return recording_workflow.analyze(trace,refs,report)
    return report
