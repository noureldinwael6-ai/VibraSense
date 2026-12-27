"""No hardware or stored profile is required for report boundary tests."""
import csv
import io
import json
import math
import zipfile

import pytest
from app import reports


def sample():
    return dict(id='sample', label='<script>unsafe()</script>', created='2026-12-12', kind='unknown',
                apparatus='bench', method='direct', density=1000, target_trials=5,
                metadata=dict(condition=dict(source='physical', apparatus='rig'), release_mm=12))


def trial(i, frequency, temp=21, stroke=12, version='VS5-M1.1'):
    return dict(id=str(i), temperature=temp, accepted=True, source='physical', reason='=1+1',
                analysis=dict(quality_version=version, automated_quality_passed=True, method='direct'),
                features=dict(measured_release_mm=stroke, frequency_hz=frequency))


def test_exclusions_and_feature_specific_counts():
    trials = [trial(i,f) for i,f in enumerate([9,10,11,None,500,600,700,800])]
    trials[4]['accepted'] = False
    trials[5]['features']['fatal'] = ['clipping']
    trials[6]['analysis']['automated_quality_passed'] = False
    trials[7].update(source='replay')
    r = reports.completion(sample(),trials)
    assert r['viscosity_cP'] is None
    g, = r['groups']
    assert g['trial_ids']==['0','1','2','3']
    f = g['statistics']['frequency_hz']
    assert (f['n'],f['mean'],f['sd'],f['cv_percent'])==(3,10,1,10)


def test_singleton_missing_zero_and_nonfinite():
    f = reports.statistics_for([trial(1,5),trial(2,math.nan)])['frequency_hz']
    assert f['n']==1 and f['sd'] is None and f['cv_percent'] is None
    assert not reports.statistics_for([trial(1,None),trial(2,math.inf)])
    f = reports.statistics_for([trial(1,0),trial(2,0)])['frequency_hz']
    assert f['sd']==0 and f['cv_percent'] is None


def test_condition_boundaries_and_demo_separation():
    trials = [trial(1,3,21),trial(2,5,23),trial(3,4,20.95),trial(4,4,None),
              trial(5,9,21,13),trial(6,3,21,12,'other'),trial(7,5),trial(8,5)]
    trials[6]['analysis']['method']='displacement'
    trials[7].update(source='demo',accepted=False)
    trials[7]['analysis'].update(practice_passed=True,temperature_before_c=21)
    rows = reports.completion(sample(),trials)['groups']
    assert [row['trial_ids'] for row in rows]==[['1','2'],['3'],['4'],['5'],['6'],['7'],['8']]
    assert [row['comparable'] for row in rows]==[True,True,False,False,True,False,False]
    assert rows[-1]['label']=='Demo · practice'
    e = sample()
    e['metadata'].pop('condition')
    assert len(reports.completion(e,trials)['groups'])==len(trials)


def test_incomplete_export_preserves_missing_evidence_and_escapes_untrusted_text():
    e, trials = sample(),[trial(1,3)]
    summary = dict(experiment=e,trials=trials,accepted=1,attempts=1,practice_completed=0,target=5,
                   completion=reports.completion(e,trials),incomplete_transfers=[dict(reason='Interrupted')])
    stream = io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:
        z.writestr('1/raw.csv',b'abc')
        reports.write_reports(z,summary)
    with zipfile.ZipFile(stream) as z:
        assert z.testzip() is None
        html = z.read('report.html').decode()
        assert '<script>' not in html and 'Interrupted' in html and 'Missing evidence' in html
        data = json.loads(z.read('experiment_summary.json'))
        refs = data['trials'][0]['exported_evidence']
        assert refs['analysis.json']['sha256'] is None
        assert refs['raw.csv']['sha256']==reports.hashlib.sha256(b'abc').hexdigest()
        row, = csv.DictReader(io.StringIO(z.read('trial_features.csv').decode('utf-8-sig')))
        assert row['reason']=="'=1+1" and row['sample_id']=='sample'
        assert float(row['frequency_hz'])==pytest.approx(3)


def test_report_uses_only_qualified_model_output(monkeypatch):
    from app import science
    exp = sample()
    releases = [trial(i, 4) for i in range(5)]
    monkeypatch.setattr(science, 'summarize_experiment', lambda _: dict(
        experiment=exp, complete=True, completion=reports.completion(exp, releases)))
    model = dict(status='diagnostic estimate', revision='fixture', candidate_cP=8)
    monkeypatch.setattr(science, 'infer_empirical', lambda _: model)
    def current():
        return reports.experiment_report('sample')['completion']
    assert current()['viscosity_cP'] is None
    model.update(status='CALIBRATED_ESTIMATE', dynamic_viscosity_cP=8, kinematic_viscosity_cSt=8)
    assert current()['viscosity_cP']==8 and current()['model_revision']=='fixture'
    releases[0]['temperature']=25
    assert current()['viscosity_cP'] is None
    exp['metadata']['condition']['source']='demo'
    for t in releases:
        t.update(source='demo',accepted=False)
        t['analysis'].update(practice_passed=True,temperature_before_c=21)
    assert current()['viscosity_cP'] is None
