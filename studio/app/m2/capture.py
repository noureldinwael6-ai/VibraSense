"""One immutable, content-addressed input for stored, archived and simulated releases."""
from dataclasses import dataclass,asdict
import csv
import hashlib
import io
import json
import math
from pathlib import Path

from .. import storage
from engines.mathlab.banks import ROOT

WATER=('water_batch1_last','water_batch1_fault','water_batch2_last')
EXAMPLE='mathlab-11001'

# Only the four built-in replay IDs are bound to the frozen M7 source files.
# Keep these hashes available in Studio without the separate development evidence tree.
ARCHIVE_SHA256={
    'water_batch1_last':'0a8377f4164b8b93161a24f81a9d8ac3990001035a190ddb497a02b7efe50061',
    'water_batch1_fault':'5508c067fa20a036346eb51f8ff9611d6941512c9a88aef5531571daba404bd7',
    'water_batch2_last':'0046ce9499010930b9a833a75c5dd3016f412aaff64c1e5703f0a021885e1987',
    EXAMPLE:'d53adb98a262eda929b1af87355234fe07be100ea9caf82d810902f1d67a201e',
}
EXAMPLE_METADATA_SHA256='3fdaccfd8a20441a624af8cbd4babb97d45532879c52a2194cf8e8d9ccafcba6'


def archive_path(name):
    if name==EXAMPLE:
        return ROOT/'capture.csv'
    if name in WATER:
        return storage.ROOT/'reference_data'/(name+'.csv')
    raise ValueError('Unknown built-in recording.')


def _verified(path, expected):
    try:
        data=path.read_bytes()
    except OSError as exc:
        raise ValueError(f'Cannot read the archived {path.name}. Check the Studio installation.') from exc
    if hashlib.sha256(data).hexdigest()!=expected:
        raise ValueError(f'Archive checksum mismatch for {path.name}. Preserve the file and check the original release.')
    return data


def example_metadata():
    return _verified(ROOT/'metadata.json',EXAMPLE_METADATA_SHA256)


def archive_identity(c):
    """Shared by the plot, both review modes and the downloaded manifest."""
    synthetic=c.name==EXAMPLE
    result=dict(name=c.name,origin=c.origin,filename=archive_path(c.name).name,verified_against='M7',
                raw_sha256=c.raw_sha256,capture_sha256=c.digest,
                time_column='time_s' if synthetic else 't_ms',time_unit='s' if synthetic else 'ms',
                xyz_columns=['bx_raw','by_raw','bz_raw'] if synthetic else ['bx','by','bz'],
                xyz_unit='counts',freshness='simulated' if synthetic else 'unknown')
    if synthetic:
        result['metadata_sha256']=EXAMPLE_METADATA_SHA256
    return result


@dataclass(frozen=True)
class Capture:
    name:str
    origin:str
    ticks:tuple  # sequence, elapsed µs, signed XYZ counts, status, validity
    meta_json:str
    density:float|None=None
    temperature:float|None=None
    reason:str=''
    raw_sha256:str=''

    def __post_init__(self):
        ticks=tuple(tuple(row) for row in self.ticks)
        if not ticks or len(ticks)>3200 or any(len(r)!=7 or not all(type(x) is int for x in r) for r in ticks):
            raise ValueError('Expected up to 3200 integer ticks with sequence, time, XYZ, status and validity.')
        if any(not 0<=r[1]<2**32 or any(not -32768<=v<=32767 for v in r[2:5]) or
               not 0<=r[5]<=255 or not 0<=r[6]<=3 for r in ticks):
            raise ValueError('Tick outside capture contract.')
        object.__setattr__(self,'ticks',ticks)
        object.__setattr__(self,'meta_json',json.dumps(self.meta,sort_keys=True,allow_nan=False))
        if any(v is not None and not math.isfinite(v) for v in (self.density,self.temperature)):
            raise ValueError('Nonfinite physical context.')

    @property
    def meta(self):
        return json.loads(self.meta_json)

    @property
    def digest(self):
        return hashlib.sha256(json.dumps(asdict(self),sort_keys=True).encode()).hexdigest()


def load(name):
    if name in ARCHIVE_SHA256:
        # Parse the exact bytes checked here, including the original timestamp column.
        original=_verified(archive_path(name),ARCHIVE_SHA256[name])
        rows=csv.DictReader(io.StringIO(original.decode('utf-8-sig'),newline=''))
    if name==EXAMPLE:
        data=json.loads(example_metadata())
        ticks=[(i,round(float(r['time_s'])*1e6),*[int(r[k+'_raw']) for k in ('bx','by','bz')],
                0 if r['missing']=='True' else 1,int(r['missing']!='True')) for i,r in enumerate(rows)]
        meta=dict(eq=data['rest_counts'],held=data['held_positive_counts'],negative=data['held_negative_counts'],
                  stretch_mm=data['stroke_mm'],release_aligned=True,reason='COMPLETE')
        return Capture(name,'synthetic',ticks,json.dumps(meta),data['density_kgm3'],data['temperature_C'],
                       raw_sha256=ARCHIVE_SHA256[name])
    if name in WATER:
        ticks=[(i,int(r['t_ms'])*1000,int(r['bx']),int(r['by']),int(r['bz']),int(r['status']),
                3 if int(r['status'])&2 else 1) for i,r in enumerate(rows)]
        return Capture(name,'recorded export',ticks,'{"freshness":"unknown"}',reason='Static references unavailable',
                       raw_sha256=ARCHIVE_SHA256[name])
    return load_trial(storage.get_trial(name))[0]


def load_trial(trial):
    """Parse and fingerprint the same snapshot of a buffered trial's two source files."""
    exp=storage.get_experiment(trial['experiment_id'])
    folder=Path(trial['folder'])
    raw=(folder/'raw.csv').read_bytes()
    metadata=(folder/'metadata.json').read_bytes()
    hashes={'raw.csv':hashlib.sha256(raw).hexdigest(),'metadata.json':hashlib.sha256(metadata).hexdigest()}
    reader=csv.reader(io.StringIO(raw.decode('utf-8-sig'),newline=''))
    next(reader,None)
    ticks=[tuple(map(int,row)) for row in reader]
    meta=json.loads(metadata)
    if meta.get('count')!=len(ticks) or str(meta.get('capture_id'))!=str(trial['capture_id']):
        raise ValueError('Raw capture does not match the saved trial.')
    meta.update(condition=exp['metadata'].get('condition'),kind=exp['kind'],apparatus=exp['apparatus'],
                experiment_id=exp['id'],density_uncertainty=exp['metadata'].get('density_uncertainty'))
    motion=trial['analysis'].get('motion')
    if motion:
        from ..motion import fingerprint
        if motion.get('ticks_sha256') and fingerprint(ticks)!=motion['ticks_sha256']:
            raise ValueError('Motion recording changed. Restore the original raw CSV.')
        if motion.get('usable'):
            # Analysis view only. Keep the device-only metadata and every M2 veto.
            meta.update(eq=motion['rest_xyz'],held=motion['hold_xyz'],eq_sd=motion['rest_mad_counts'],
                        held_sd=motion['hold_mad_counts'],onset=motion['release_index'],
                        inferred_references=True)
    reason='' if trial['accepted'] or trial['analysis'].get('practice_passed') else trial['reason'] or 'Rejected release'
    return Capture(trial['id'],trial['source'],ticks,json.dumps(meta),exp['density'],trial['temperature'],reason,
                   hashes['raw.csv']),hashes
