"""Explicit one-case replay of original V6, with its synthetic profile kept in memory."""
import csv
import json
from zipfile import ZipFile

import pytest

from engines.v6 import analysis
from m1_port import ROOT, archived_release


def test_case0_inverse_and_known_reference_replay():
    meta,rows=archived_release()
    root='VibraSense_6/validation/reference_learning/'
    with ZipFile(ROOT/'archives/VibraSense6_Original_Unmodified.zip') as z:
        saved=json.loads(z.read(root+'case0_A12/result.json'))
        profile=json.loads(z.read(root+'synthetic_reference_profile.json'))
        truth=next(csv.DictReader(z.read(root+'learning_results.csv').decode().splitlines()))
    assert saved['source']==profile['source']=='synthetic_validation'
    expected=saved['viscosity']
    assert profile['model_version']==expected['model_version']==analysis.MODEL_VERSION
    assert profile['reference_count']==6
    # The held-out synthetic truth exercises the fixed-viscosity branch separately.
    # It is never passed to the free inverse or written to a Studio profile.
    result=analysis.analyze(meta,rows,saved['density_kg_m3'],saved['temperature_C'],
                            profile=profile,apparatus=expected['apparatus_constraints'],
                            known_reference_cP=float(truth['true_mu_cP']))
    assert not result['features']['fatal']
    inverse=result['viscosity']
    assert inverse['status']==expected['status']=='VIRTUAL_ESTIMATE'
    assert inverse['reference_ranking_used'] and inverse['reference_count']==6
    assert inverse['candidate_scenarios']==expected['candidate_scenarios']==13824
    assert inverse['ambiguous'] and not inverse['calibrated']
    assert inverse['dynamic_viscosity_cP'] is None and inverse['kinematic_viscosity_cSt'] is None
    for key in ('preferred','unrestricted'):
        actual,baseline=inverse[key],expected[key]
        for field in ('candidate_cP','compatible_cP','score','scenario_count','case_count'):
            assert actual[field]==pytest.approx(baseline[field],rel=1e-7)
    ref=result['water_reference']
    assert not ref['calibrated'] and ref['candidate_scenarios']==144
    assert ref['known_reference_cP']==4.7 and ref['reference_scenario_ids']
    assert set(ref['reference_scenario_ids'])<=set(profile['scenario_ids'])
    print('Synthetic case0_A12, ranked and unrestricted candidates (cP), ranked range (cP), fixed-reference scenarios',
          inverse['preferred']['candidate_cP'],inverse['unrestricted']['candidate_cP'],
          inverse['preferred']['compatible_cP'],len(ref['reference_scenario_ids']))
