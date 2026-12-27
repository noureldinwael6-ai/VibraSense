"""Resolve only opaque, server-issued result IDs. No model-supplied files or configuration."""
from collections import OrderedDict
import hashlib
import json
import threading
import uuid

from .. import storage, twin_api
from ..m2 import service as analysis
from ..m3 import repository

_receipts = OrderedDict()
_lock = threading.Lock()


def dispositions(setup):
    with storage.connect() as db:
        rows = db.execute("""SELECT t.id,t.accepted FROM trials t
                             JOIN experiments e ON t.experiment_id=e.id
                             WHERE e.apparatus=? ORDER BY t.id""", (setup,))
        return {key: bool(accepted) for key, accepted in rows}


def remember(operation, request, result):
    """Snapshot the outcome of an explicit calibration hub action without changing the profile."""
    key = uuid.uuid4().hex
    decisions = dispositions(request['setup']) if result.get('revision') else {}
    with _lock:
        _receipts[key] = dict(operation=operation, setup=request['setup'], method=request.get('method'),
                              result=result, digest=repository.identifier(result), decisions=decisions)
        if len(_receipts) > 24:
            _receipts.popitem(last=False)
    return dict(result, assistant_id=key)


def check_setup(setup):
    if setup and setup.startswith('rig-'):
        try:
            repository.setup(setup)
        except ValueError:
            return False
    return True


def load_result(kind, ident):
    if kind == 'analysis':
        with analysis.lock:
            job = analysis.find(ident)
            if job['status'] != 'done':
                raise ValueError('Wait for the analysis to finish.')
            path = job['prefix'].with_suffix('.json')
            if path.stat().st_size > 16_000_000:
                raise ValueError('This result exceeds the review limit.')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != job['output_sha256']:
            raise ValueError('Analysis evidence changed. Run a new comparison.')
        data = json.loads(raw)
        if data['sha256'] != job['sha256']:
            raise ValueError('Capture identity mismatch.')
        meta = data['meta']
        setup = meta.get('apparatus')
        if meta.get('experiment_id'):
            trial = storage.get_trial(data['name'])
            data['disposition'] = 'accepted' if trial['accepted'] else 'excluded'
            if analysis.load(data['name']).digest != data['sha256']:
                raise ValueError('Trial evidence changed. Open a new comparison.')
        return data, setup, job['output_sha256']
    if kind == 'twin':
        result = twin_api.result(ident)
        return result, result['config']['setup'], repository.identifier(result['config'])
    with _lock:
        record = _receipts.get(ident)
    if not record:
        raise ValueError('This calibration result expired. Review it in the hub.')
    result = record['result']
    setup = record['setup']
    if result.get('revision'):
        from ..m3.service import active, version
        if active(setup).get(record['method']) != result['revision']:
            raise ValueError('The approved revision changed. Evaluate this sample again.')
        current = dispositions(setup)
        if any(current.get(key) != decision for key, decision in record['decisions'].items()):
            raise ValueError('A saved trial disposition changed. Evaluate this sample again.')
        version(result['revision'])
    return dict(result, operation=record['operation']), setup, record['digest']
