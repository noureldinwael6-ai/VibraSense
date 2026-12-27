"""Targeted replay, review and download check on loopback with no physical device."""
import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    from app.m2 import capture

    # The harness has already checked its disposable data root. No real measurements.
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'studio/tests'))
    from test_m8_ruler import measured, points, TRAIN, HOLD, service, approve
    from test_m8_fluid_consistency import save_standard
    from test_m8_rheology import save_rate_fixture
    from test_m8_nonlinear_damping import save_drag_fixture
    from test_m8_history_damping import save_memory_fixture
    from test_m8_nonlinear_inverse import save_inverse_fixture
    from test_m8_magnetic_winding import save_loop_fixture
    from test_m8_relaxation import save_return
    from app import storage
    setup=measured(odr='200')['id']
    points(setup,'training',TRAIN)
    points(setup,'holdout',HOLD)
    revision=service.build(setup,'ruler')
    approve(revision)
    trial=save_standard(setup,revision)
    rate_trial=save_rate_fixture(setup,revision)
    drag_trial=save_drag_fixture(setup,revision)
    memory_trial=save_memory_fixture(setup,revision)
    inverse_trial=save_inverse_fixture(setup,revision)
    loop_trial=save_loop_fixture(setup)
    return_trial=save_return(setup,revision,.52,6.,.49)

    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_default_timeout(20000)
    rate_exp=storage.get_trial(rate_trial)['experiment_id']
    page.goto(url+'/web/hub.html#campaigns')
    page.select_option('#rig',setup)
    page.select_option('#exp',rate_exp)
    assert page.input_value('#flowLaw')=='' and not page.locator('#flowConditions').is_visible()
    page.select_option('#flowLaw','newtonian')
    assert page.locator('#flowBasis').is_visible() and not page.locator('#flowIndex').is_visible()
    page.select_option('#flowLaw','rate_dependent')
    assert page.input_value('#campaignRole')=='diagnostic' and page.locator('#campaignRole').is_disabled()
    for field,v in dict(batch='Software control',refT='25',unc='0.1',flowBasis='Synthetic reference curve',
                        flowMin='0',flowMax='20',flowRate='2',flowIndex='0.5',flowTime='0.2').items():
        page.fill('#'+field,v)
    page.click('[data-op="register"]')
    page.locator('.response',has_text='1 releases archived').wait_for()
    print('PASS diagnostic reference registration and condition fields in Calibration hub',flush=True)
    page.goto(url)
    page.locator('[data-mode-choice="advanced"]:visible').first.click()
    page.locator('button.nav-link[data-page="history"]').first.click()
    for name in ('water_batch1_fault',capture.EXAMPLE):
        page.select_option('#replay-file',name)
        page.click('[data-act="replay-water"]')
        modal=page.locator('.modal')
        modal.locator('#replay-raw').wait_for()
        synthetic=name==capture.EXAMPLE
        assert ('801 simulated samples' if synthetic else '1501 recorded samples') in modal.inner_text()
        assert ('Synthetic waveform' if synthetic else 'Sensor freshness is unknown') in modal.inner_text()
        assert 'Verified against M7' in modal.inner_text()
        modal.locator('[data-act="preprocess"]').click()
        modal.locator('.recovery').wait_for()
        assert 'Kinematic viscosity · Withheld' in modal.inner_text()
        modal.locator('.method-selection summary').first.click()
        timing=modal.locator('.method-selection')
        assert 'Sphere Reynolds number · withheld' in timing.inner_text()
        assert 'Sphere drag comparison · withheld' in timing.inner_text()
        assert 'Vessel confinement · withheld' in timing.inner_text()
        assert 'Buoyancy and added mass · withheld' in timing.inner_text()
        assert 'Spring extension and tension · withheld' in timing.inner_text()
        assert 'Restoring force · withheld' in timing.inner_text()
        assert 'Mechanical friction and dry loss · withheld' in timing.inner_text()
        label='Peak and zero-crossing timing · '+('diagnostic' if synthetic else 'withheld')
        assert label in timing.inner_text()
        spectral='Frequency-domain comparison · '+('withheld' if synthetic else 'diagnostic')
        assert spectral in timing.inner_text()
        if synthetic:
            assert 'three cycles in each half' in timing.inner_text()
        else:
            assert 'Half-power width' in timing.inner_text() and 'Magnetic loss · withheld' in timing.inner_text()
            profile=timing.locator('svg[aria-label="Observed and steady-tone power relative to each peak"]')
            assert profile.is_visible() and profile.locator('polyline').count()==2
        decrement='Magnetic logarithmic decrement · '+('diagnostic' if synthetic else 'withheld')
        assert decrement in timing.inner_text()
        envelope='Robust magnetic envelope · '+('diagnostic' if synthetic else 'withheld')
        assert envelope in timing.inner_text()
        assert 'Linear damping · withheld' in timing.inner_text()
        assert 'Weak-form comparison · withheld' in timing.inner_text()
        assert 'Energy dissipation · withheld' in timing.inner_text()
        assert 'History-dependent damping · withheld' in timing.inner_text()
        assert 'Fluid history force · withheld' in timing.inner_text()
        assert 'Flow behavior · withheld' in timing.inner_text()
        assert 'Signed force balance · withheld' in timing.inner_text()
        assert 'Magnetic winding · withheld' in timing.inner_text()
        assert 'Overdamped relaxation · withheld' in timing.inner_text()
        assert 'Decay likelihood · withheld' in timing.inner_text()
        assert 'Nonlinear inverse model · withheld' in timing.inner_text()
        assert 'Nonlinear damping · withheld' in timing.inner_text()
        if synthetic:
            for text in ('Median loss rate','Ordinary slope','Log residual RMS','Direct median of 45 slopes','Noise sensitivity'):
                assert text in timing.inner_text(),text
            assert 'Zero crossings ·' in timing.inner_text() and 'Timing sensitivity' in timing.inner_text()
            assert 'µs' in timing.inner_text() and 'Simulated input only' in timing.inner_text()
            for text in ('Peaks · δ =','Troughs · δ =','noise sensitivity','cycles over','1/s'):
                assert text in timing.inner_text(),text
        else:
            assert 'A trace median cannot define zero' in timing.inner_text()
        modal.locator('[data-act="refine-signal"]').click()
        modal.locator('.method-selection:has-text("Advanced magnetic analysis")').wait_for()
        assert 'Observed turns · selected' in modal.inner_text()
        assert 'Damped sinusoid · rejected' in modal.inner_text()
        assert spectral in timing.inner_text()
        assert decrement in timing.inner_text()
        assert envelope in timing.inner_text()
        with page.expect_download() as download:
            modal.locator('.preprocessing a[download]').click()
        with zipfile.ZipFile(download.value.path()) as z:
            manifest=json.loads(z.read('manifest.json'))
            assert manifest['source']['archive']['name']==name
            assert hashlib.sha256(z.read('raw.csv')).hexdigest()==capture.ARCHIVE_SHA256[name]
            assert ('metadata.json' in z.namelist())==synthetic
            assert not manifest['qualified'] and manifest['selection']['mode']=='advanced'
            assert not manifest['turn_timing']['qualified']
            assert bool(manifest['turn_timing']['runs'])==synthetic
            assert manifest['magnetic_winding']['status']=='withheld'
            assert manifest['magnetic_winding']['simulated']==synthetic
            frequency=manifest['frequency_domain']
            assert not frequency['qualified'] and frequency['simulated']==synthetic
            band=frequency['runs'][0]
            if synthetic:
                assert band['status']=='withheld' and 'frequency_hz' not in band
            else:
                assert band['loss']['status']=='withheld' and band['reused_split']
                assert f"{band['frequency_hz']:.5f} Hz" in timing.inner_text()
                assert abs(sum(band['power_fraction'])-1)<1e-9
            loss=manifest['log_decrement']
            assert not loss['qualified'] and loss['simulated']==synthetic
            robust=manifest['robust_envelope']
            assert not robust['qualified'] and robust['simulated']==synthetic
            assert manifest['linear_damping']['status']=='withheld' and not manifest['linear_damping']['runs']
            assert manifest['weak_form']['status']=='withheld' and not manifest['weak_form']['runs']
            assert manifest['force_balance']['status']=='withheld' and not manifest['force_balance']['runs']
            assert manifest['physical_uncertainty']['status']=='withheld'
            assert 'Physical uncertainty · withheld' in timing.inner_text()
            inverse=manifest['inverse_identifiability']
            assert inverse['status']=='withheld' and inverse['dynamic_cP'] is None and 'linear' not in inverse
            assert 'Inverse identifiability · withheld' in timing.inner_text()
            assert manifest['energy_loss']['status']=='withheld' and not manifest['energy_loss']['runs']
            assert manifest['mechanical_loss']['status']=='withheld' and not manifest['mechanical_loss']['runs']
            assert manifest['nonlinear_damping']['status']=='withheld'
            if synthetic:
                assert loss['runs'][0]['peaks']['pairs'] and loss['runs'][0]['troughs']['pairs']
                fit=robust['runs'][0]
                assert len(fit['points'])==10 and fit['pair_count']==45
                readout=timing.locator('strong',has_text='Median loss rate').inner_text()
                assert readout.endswith(' 1/s')
                assert abs(float(readout.split()[-2])-fit['rate_per_s'])<=.000005
            else:
                assert loss['status']=='withheld' and 'equilibrium' in loss['reason']
                assert robust['status']=='withheld' and 'equilibrium' in robust['reason']
                assert not robust['runs'] and 'Median loss rate' not in timing.inner_text()
        assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        page.keyboard.press('Escape')
        modal.wait_for(state='hidden')
        print('PASS',name,'replay, timing, frequency comparison, damping checks and ZIP',flush=True)
    page.locator(f'[data-act="view-experiment"][data-id="{rate_exp}"]').click()
    page.locator(f'[data-act="view-trial"][data-id="{rate_trial}"]').click()
    page.locator(f'[data-act="replay-trial"][data-id="{rate_trial}"]').click()
    modal.locator('[data-act="preprocess"]').click()
    timing.locator('summary').first.click()
    with page.expect_download() as download:
        modal.locator('.preprocessing a[download]').click()
    with zipfile.ZipFile(download.value.path()) as z:
        report=json.loads(z.read('manifest.json'))
        flow=report['fluid_consistency']
        v=flow['interpretation']
        assert v['status']=='apparent' and flow['reynolds'] is None and report['sphere_drag']['status']=='withheld'
        sensitivity=report['physical_uncertainty']['fluid']
        assert 'reynolds' not in sensitivity and sensitivity['apparent_cP']['range']==v['dynamic_range_cP']
        assert 'The flow index, time scale and reference rate' in timing.inner_text()
        assert report['inverse_identifiability']['steady']['status']=='withheld'
        assert 'A rate-dependent reference cannot support' in timing.inner_text()
        for text in ('Apparent viscosity · model dependent',f"Apparent μ · {v['dynamic_cP']:.5g} cP",
                     f"Rate proxy U/a · {v['rate_proxy_per_s']:.5g} 1/s",'shear thinning',
                     'Flow evidence · Synthetic reference curve','Sphere Reynolds number · withheld'):
            assert text in timing.inner_text(),text
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print('PASS apparent viscosity, documented rate conditions, Newtonian-only refusals and ZIP',flush=True)
    page.keyboard.press('Escape')
    modal.wait_for(state='hidden')
    experiment=storage.get_trial(trial)['experiment_id']
    page.locator(f'[data-act="view-experiment"][data-id="{experiment}"]').click()
    page.locator(f'[data-act="view-trial"][data-id="{trial}"]').click()
    page.locator(f'[data-act="replay-trial"][data-id="{trial}"]').click()
    modal.locator('[data-act="preprocess"]').click()
    timing.locator('summary').first.click()
    for text in ('Linear damping · conditional','Mechanical decay β','Damping ratio ζ','Total coefficient c',
                 'Sphere Reynolds number · conditional','Viscosity units · independent reference',
                 'Sphere drag comparison · conditional','Schiller–Naumann','Unsteady parameter α',
                 'Vessel confinement · conditional','Sphere / vessel diameter · 0.2','Sidewall · 40 mm',
                 'Inside bottom','Free surface','Sidewall factor · withheld',
                 'Buoyancy and added mass · conditional','Measured moving mass · 25 g',
                 'Spring extension and tension · conditional','Stiffness · 7 N/m','Tension demand',
                 'beyond the shared calibration span','After release · conditional',
                 'Displaced fluid mass','Static load','Timing and isolated sphere ranges disagree',
                 'Stokes fails at least one local screen','Finite-Re magnitude','Stokes reference',
                 'Dynamic μ · 10 ± 0.1 cP','Kinematic ν · 10.02 cSt','Reference Software control',
                 'Flow behavior · unknown',
                 'Physical uncertainty · conflict','The shared zero cancels from travel',
                 'Inverse identifiability · conflict','Viscosity cannot be isolated from this release',
                 'Decay likelihood · ready','independent Gaussian displacement errors',
                 'Weak-form comparison · conditional','Weak estimate β','two-cycle windows','Integrated residual RMS',
                 'Energy dissipation · conditional','Spring energy at first and last turns','Weak-form model',
                 'Mechanical friction and dry loss · ambiguous','Zero sliding friction remains possible',
                 'Signed force balance · conflict','Refine to check competing models.',
                 'No dry loss was subtracted','This release cannot separate them',
                 'Equivalent viscous loss','Unresolved half-swing changes · 2 of 8',
                 'N·s/m','Direct projection','Residual RMS','ruler envelope'):
        assert text in timing.inner_text(),text
    modal.locator('[data-act="refine-signal"]').click()
    modal.locator('.method-selection:has-text("Advanced magnetic analysis")').wait_for()
    assert 'Linear damping · conditional' in timing.inner_text()
    assert 'Weak-form comparison · conditional' in timing.inner_text()
    assert 'Energy dissipation · conditional' in timing.inner_text()
    assert 'Nonlinear damping · withheld' in timing.inner_text()
    with page.expect_download() as download:
        modal.locator('.preprocessing a[download]').click()
    with zipfile.ZipFile(download.value.path()) as z:
        manifest=json.loads(z.read('manifest.json'))
        linear=manifest['linear_damping']
        mechanical=manifest['mechanical_loss']
        assert mechanical['status']=='ambiguous' and mechanical['experiment_kind']=='known'
        assert mechanical['dry_correction_N_s_m'] is None and mechanical['fluid_loss_N_s_m'] is None
        bound=mechanical['runs'][0]
        assert bound['observed_loss_J']==manifest['energy_loss']['runs'][0]['loss_range_J']
        assert f"Sliding friction · 0 to {1000*bound['friction_N'][1]:.5g} mN" in timing.inner_text()
        assert 'Total linear loss · '+' to '.join(f'{v:.5g}' for v in bound['linear_total_N_s_m'])+' N·s/m' in timing.inner_text()
        print('PASS ambiguous sliding friction, total linear loss, no dry correction and matching ZIP',flush=True)
        flow=manifest['fluid_consistency']
        assert f"Re {flow['reynolds']:.4g}" in timing.inner_text() and not flow['qualified']
        assert flow['motion']['diameter_mm']==20 and flow['fluid']['density_kg_m3']==998
        print('PASS simulated standard, Reynolds number, viscosity units and ZIP',flush=True)
        drag=manifest['sphere_drag']
        assert drag['reynolds_range']==flow['reynolds_range'] and drag['cycle_law'] is None
        assert drag['stokes_screen']=='outside' and drag['unsteady']['status']=='outside'
        assert f"{drag['benchmark']['factor']:.4g}× Stokes" in timing.inner_text()
        assert 'cannot establish quasi-steady drag over a cycle' in timing.inner_text()
        print('PASS simulated standard, steady sphere comparison, local Stokes screens and ZIP',flush=True)
        vessel=manifest['confinement']
        assert vessel['setup']==manifest['source']['sphere_setup'] and vessel['applied_correction'] is None
        assert vessel['end_correction'] is None and vessel['tube']['status']=='withheld'
        for key in ('bottom','surface'):
            g=vessel['observed'][key]
            assert f"{g['min_mm']:.4g} mm" in timing.inner_text() and f"row {g['row']}" in timing.inner_text()
        print('PASS simulated vessel, minimum gaps, withheld sidewall factor and ZIP',flush=True)
        balance=manifest['buoyancy']
        uncertainty=manifest['physical_uncertainty']
        models=uncertainty['models']
        assert uncertainty['status']=='conflict' and not uncertainty['qualified'] and not models['provisional']
        assert uncertainty['fluid']['reynolds']['range']==flow['reynolds_range']
        assert f"Timing decay · conditional · {models['timing']['decay_per_s']['value']:.5g} 1/s" in timing.inner_text()
        assert 'Isolated sphere decay · conflict' in timing.inner_text()
        assert 'Both readings with shared uncertainty · 24.9 to 25.1 °C' in timing.inner_text()
        travel=timing.locator('.uncertainty-detail').filter(has_text='Vertical travel')
        travel.locator('summary').click()
        assert 'Shared zero (mm)' in travel.inner_text() and '→ unchanged' in travel.inner_text()
        assert ' to '.join(f'{v:.5g}' for v in uncertainty['travel_mm']['range']) in travel.inner_text()
        assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        print('PASS physical sensitivity, shared inputs, isolated model conflict, probe range and ZIP',flush=True)
        inverse=manifest['inverse_identifiability']
        assert inverse['status']=='conflict' and not inverse['qualified'] and not inverse['provisional']
        assert inverse['dynamic_cP'] is None and inverse['kinematic_cSt'] is None
        splits=timing.locator('.inverse-splits')
        splits.locator('summary').click()
        assert 'amplified 100×' in splits.inner_text() and 'Neither split was measured' in splits.inner_text()
        assert f"{100*inverse['linear']['zero_possible_share']:.5g}%" in splits.inner_text()
        contrast=timing.locator('.inverse-contrast')
        contrast.locator('summary').click()
        example=inverse['steady']
        assert example['fixed_scale']=='separated' and 'the same steady resistance' in contrast.inner_text()
        assert contrast.inner_text().count(f"total {example['matched'][0]['total_N_s_m']:.5g} N·s/m")==2
        assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        print('PASS inverse ambiguity, identical resistance examples, independent contrasts and ZIP',flush=True)
        check=manifest['force_balance']
        assert check['status']=='conflict' and not check['provisional'] and check['physical_residual_N'] is None
        run=check['runs'][0]
        for key,label,status in [('timing','Timing inertia','conditional'),('isolated','Isolated sphere inertia','conflict')]:
            model=run[key]
            assert model['status']==status and label+' · '+status in timing.inner_text()
            assert len(model['tests'])==model['test_count']==10
            assert f"relative residual {100*model['relative_residual']:.5g}%" in timing.inner_text()
            assert f"Signed residual · {1000*model['peak']['residual_N']:.5g} mN" in timing.inner_text()
        assert 'The mass range disagrees with timing.' in timing.inner_text()
        print('PASS signed force balance, separate timing and isolated inertia, projected residuals and ZIP',flush=True)
        assert not balance['qualified'] and balance['timing']['status']=='disjoint'
        assert balance['sample']['trial']==trial and balance['sample']['revision']==vessel['revision']
        assert f"Sphere buoyancy · {balance['static']['buoyancy_N']['value']:.4g} N" in timing.inner_text()
        assert f"Ideal added mass · {balance['added']['added_kg']['value']*1000:.4g} g" in timing.inner_text()
        print('PASS simulated buoyancy, isolated added inertia, timing disagreement and ZIP',flush=True)
        spring=manifest['spring_tension']
        assert spring['static_load_N']==balance['static']['downward_load_N'] and not spring['qualified']
        assert f"Predicted static extension · {spring['static_extension_mm']['value']:.4g} mm" in timing.inner_text()
        assert f"Minimum at row {spring['observed']['minimum']['row']}" in timing.inner_text()
        assert b'spring_demand_low_N' in z.read('processed.csv').splitlines()[0]
        print('PASS simulated spring, signed travel, extrapolation warning, tension demand and ZIP',flush=True)
        assert manifest['nonlinear_damping']['status']=='withheld'
        assert manifest['history_damping']['status']=='withheld'
        sphere=manifest['history_force']['runs'][0]['sphere']
        assert sphere['status']=='withheld' and sphere['low_re_screen']=='outside' and 'mean_N' not in sphere
        assert f"Sphere coefficient · {sphere['coefficient']:.5g} kg/√s" in timing.inner_text()
        assert 'The coefficient alone cannot justify a force.' in timing.inner_text()
        assert manifest['nonlinear_inverse']['status']=='withheld'
        assert 'Linear residuals are already within ruler uncertainty' in timing.inner_text()
        assert 'History-dependent damping · withheld' in timing.inner_text()
        d=manifest['likelihood']
        assert not d['qualified'] and d['status']=='conditional'
        g=d['runs'][0]
        assert len(g['residuals_mm'])==g['observations']
        assert len(g['profile'])==g['profile_points']
        assert g['support_per_s'][0]<.65<g['support_per_s'][1]
        for label in ('Decay likelihood · conditional',f"Most likely β · {g['beta_per_s']:.6g} 1/s",
                      'Likelihood support · '+' to '.join(f'{v:.6g}' for v in g['support_per_s'])+' 1/s',
                      'With twice the noise · '+' to '.join(f'{v:.6g}' for v in g['double_sigma_support_per_s'])+' 1/s',
                      'no confidence level'):
            assert label in timing.inner_text(),label
        weak=manifest['weak_form']['runs'][0]
        assert len(weak['windows'])==weak['window_count']==5
        assert weak['status']=='conditional' and abs(weak['beta_per_s']-.65)<.002
        assert f"Weak estimate β · {weak['beta_per_s']:.4g} 1/s" in timing.inner_text()
        loss=manifest['energy_loss']['runs'][0]
        assert len(loss['half_swings'])==8 and len(loss['turns'])==9
        assert abs(loss['net_loss_J']*1e6-418)<1.
        assert f"Net loss · {loss['net_loss_J']*1e6:.4g} µJ" in timing.inner_text()
        assert f"Equivalent viscous loss · {loss['coefficient_N_s_m']:.4g} N·s/m" in timing.inner_text()
        fit=linear['runs'][0]
        assert not linear['qualified'] and linear['revision']==revision['id']
        assert len(fit['residuals_mm'])==fit['observations']
        assert abs(fit['beta_per_s']-.65)<.01 and fit['coefficient']['status']=='conditional'
        assert f"{fit['beta_per_s']:.4g}" in timing.inner_text()
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print('PASS simulated ruler trial, turn, weak, energy, likelihood estimate, both support intervals and ZIP',flush=True)
    page.keyboard.press('Escape')
    modal.wait_for(state='hidden')
    experiment=storage.get_trial(drag_trial)['experiment_id']
    page.locator(f'[data-act="view-experiment"][data-id="{experiment}"]').click()
    page.locator(f'[data-act="view-trial"][data-id="{drag_trial}"]').click()
    page.locator(f'[data-act="replay-trial"][data-id="{drag_trial}"]').click()
    modal.locator('[data-act="preprocess"]').click()
    timing.locator('summary').first.click()
    assert 'Nonlinear damping · ready' in timing.inner_text()
    assert 'Weak-form comparison · conflict' in timing.inner_text()
    assert 'Energy dissipation · conflict' in timing.inner_text()
    refine=modal.locator('[data-act="refine-signal"]')
    assert 'compare drag' in refine.inner_text().lower()
    refine.click()
    timing.locator('h4',has_text='Nonlinear damping · conditional').wait_for()
    for text in ('Linear refit','Linear plus quadratic','AICc improvement','Quadratic coefficient','kg/m','1/m'):
        assert text in timing.inner_text(),text
    with page.expect_download() as download:
        modal.locator('.preprocessing a[download]').click()
    with zipfile.ZipFile(download.value.path()) as z:
        manifest=json.loads(z.read('manifest.json'))
        drag=manifest['nonlinear_damping']
        assert manifest['weak_form']['status']=='conflict'
        assert 'coefficient_N_s_m' not in manifest['weak_form']['runs'][0]
        assert manifest['energy_loss']['status']=='conflict'
        assert manifest['mechanical_loss']['status']=='conflict' and 'Mechanical friction and dry loss · conflict' in timing.inner_text()
        assert manifest['force_balance']['status']=='conflict' and not manifest['force_balance']['runs']
        assert 'linear' not in manifest['inverse_identifiability'] and 'steady' not in manifest['inverse_identifiability']
        assert manifest['likelihood']['status']=='conflict' and 'Decay likelihood · conflict' in timing.inner_text()
        assert 'support_per_s' not in manifest['likelihood']['runs'][0]
        assert 'Competing damping evidence' in timing.inner_text()
        assert manifest['nonlinear_inverse']['status']=='withheld'
        assert 'Quadratic drag already fits within ruler uncertainty' in timing.inner_text()
        assert 'coefficient_N_s_m' not in manifest['energy_loss']['runs'][0]
        g=drag['runs'][0]
        assert not drag['qualified'] and drag['status']=='conditional'
        assert len(g['linear']['residuals_mm'])==len(g['quadratic']['residuals_mm'])==g['observations']
        q=g['quadratic']['q_per_m']
        assert abs(q-10.)<.15 and f'{q:.4g} 1/m' in timing.inner_text()
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print('PASS simulated quadratic drag, weak-form and energy conflicts, AICc, displayed q and ZIP',flush=True)
    page.keyboard.press('Escape')
    modal.wait_for(state='hidden')
    experiment=storage.get_trial(memory_trial)['experiment_id']
    page.locator(f'[data-act="view-experiment"][data-id="{experiment}"]').click()
    page.locator(f'[data-act="view-trial"][data-id="{memory_trial}"]').click()
    page.locator(f'[data-act="replay-trial"][data-id="{memory_trial}"]').click()
    modal.locator('[data-act="preprocess"]').click()
    timing.locator('summary').first.click()
    assert 'History-dependent damping · ready' in timing.inner_text()
    assert 'Fluid history force · ready' in timing.inner_text()
    refine=modal.locator('[data-act="refine-signal"]')
    assert 'memory' in refine.inner_text().lower()
    refine.click()
    timing.locator('h4',has_text='History-dependent damping · conditional').wait_for()
    with page.expect_download() as download:
        modal.locator('.preprocessing a[download]').click()
    with zipfile.ZipFile(download.value.path()) as z:
        manifest=json.loads(z.read('manifest.json'))
        d=manifest['history_damping']
        force=manifest['history_force']
        assert force['status']=='diagnostic' and force['fluid_force_N'] is None
        assert force['runs'][0]['sphere']['status']=='withheld'
        fit=force['runs'][0]['exponential']
        assert fit['range_N'][0]<0<fit['range_N'][1]
        for label in ('Fluid history force · diagnostic','Exponential velocity memory · ambiguous',
                      f"Mean · {1000*fit['mean_N']:.5g} mN",'direction unresolved','Sphere acceleration history · withheld'):
            assert label in timing.inner_text(),label
        assert d['status']=='conditional' and not d['qualified']
        g=d['runs'][0]
        assert len(g['memory']['residuals_mm'])==g['observations']
        assert abs(g['tau_s']-.3125)<.006
        for label in (f"Relaxation time τ · {g['tau_s']:.4g} s",f"Memory coupling g · {g['coupling_per_s2']:.4g} 1/s²",
                      f"Memory fit RMS · {g['memory']['residual_rms_mm']:.4g} mm",'from earlier motion'):
            assert label in timing.inner_text(),label
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print('PASS simulated exponential memory, hold check, displayed time, coupling, RMS and ZIP',flush=True)
    print('PASS separate history models, low-Re refusal, unresolved force direction and matching ZIP',flush=True)
    page.keyboard.press('Escape')
    modal.wait_for(state='hidden')
    experiment=storage.get_trial(inverse_trial)['experiment_id']
    page.locator(f'[data-act="view-experiment"][data-id="{experiment}"]').click()
    page.locator(f'[data-act="view-trial"][data-id="{inverse_trial}"]').click()
    page.locator(f'[data-act="replay-trial"][data-id="{inverse_trial}"]').click()
    modal.locator('[data-act="preprocess"]').click()
    timing.locator('summary').first.click()
    assert 'Nonlinear inverse model · ready' in timing.inner_text()
    assert 'Restoring force · ready' in timing.inner_text()
    refine=modal.locator('[data-act="refine-signal"]')
    assert 'spring' in refine.inner_text().lower()
    refine.click()
    timing.locator('h4',has_text='Nonlinear inverse model · conditional').wait_for()
    with page.expect_download() as download:
        modal.locator('.preprocessing a[download]').click()
    with zipfile.ZipFile(download.value.path()) as z:
        manifest=json.loads(z.read('manifest.json'))
        d=manifest['nonlinear_inverse']
        model=manifest['restoring_force']
        assert model['status']=='conditional' and 'Restoring force · conditional' in timing.inner_text()
        run=model['runs'][0]
        rows=list(csv.DictReader(z.read('processed.csv').decode().splitlines()))
        assert not rows[run['start']-1]['restoring_N'] and not rows[run['stop']]['tangent_N_m']
        for point in (run['minimum'],run['maximum']):
            for key in ('restoring_N','tangent_N_m'):
                assert float(rows[point['row']][key])==point[key]
            assert f"{point['restoring_N']:.6g} N" in timing.inner_text()
            assert f"Tangent stiffness {point['tangent_N_m']:.6g} N/m" in timing.inner_text()
        assert d['status']=='conditional' and not d['qualified']
        g=d['runs'][0]
        assert g['selected']=='cubic' and abs(g['cubic_N_m3']-7000.)<35.
        assert len(g['cubic']['starts'])==2 and len(g['cubic']['residuals_mm'])==g['observations']
        for label in (f"Cubic stiffness k₃ · {g['cubic_N_m3']:.6g} N/m³",'Two starts',
                      'Hardening · sensitivity '+' to '.join(f'{v:.6g}' for v in g['cubic_range_N_m3'])+' N/m³'):
            assert label in timing.inner_text(),label
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print('PASS simulated cubic stiffness, two starts, displayed sign, sensitivity and ZIP',flush=True)
    print('PASS signed restoring force and tangent stiffness at both extrema, displayed values and bounded ZIP rows',flush=True)
    page.keyboard.press('Escape')
    modal.wait_for(state='hidden')
    experiment=storage.get_trial(loop_trial)['experiment_id']
    page.locator(f'[data-act="view-experiment"][data-id="{experiment}"]').click()
    page.locator(f'[data-act="view-trial"][data-id="{loop_trial}"]').click()
    page.locator(f'[data-act="replay-trial"][data-id="{loop_trial}"]').click()
    modal.locator('[data-act="preprocess"]').click()
    timing.locator('summary').first.click()
    for label in ('Magnetic winding · diagnostic','XY · +1 · counterclockwise','XZ · withheld',
                  'YZ · withheld','Simulated input. Count loops','This cannot establish rotation'):
        assert label in timing.inner_text(),label
    diagram=timing.locator('svg[aria-label="XY magnetic path around measured equilibrium"]')
    assert diagram.is_visible()
    with page.expect_download() as download:
        modal.locator('.preprocessing a[download]').click()
    with zipfile.ZipFile(download.value.path()) as z:
        d=json.loads(z.read('manifest.json'))['magnetic_winding']
        assert d['simulated'] and not d['qualified'] and d['status']=='diagnostic'
        g=d['runs'][0]
        p=g['planes'][0]
        assert p['winding']==1 and len(p['cycles'])==g['windows']
        assert len(diagram.locator('polyline').get_attribute('points').split())==len(p['example']['counts'])
        assert f"Minimum clearance · {p['min_clearance_scales']:.4g} noise scales" in timing.inner_text()
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print('PASS demo XY winding sign, observed path, clearance, unresolved planes and ZIP',flush=True)
    page.keyboard.press('Escape')
    modal.wait_for(state='hidden')
    experiment=storage.get_trial(return_trial)['experiment_id']
    page.locator(f'[data-act="view-experiment"][data-id="{experiment}"]').click()
    page.locator(f'[data-act="view-trial"][data-id="{return_trial}"]').click()
    page.locator(f'[data-act="replay-trial"][data-id="{return_trial}"]').click()
    modal.locator('[data-act="preprocess"]').click()
    timing.locator('summary').first.click()
    assert 'Overdamped relaxation · ready' in timing.inner_text()
    refine=modal.locator('[data-act="refine-signal"]')
    assert 'compare return rates' in refine.inner_text()
    refine.click()
    timing.locator('h4',has_text='Overdamped relaxation · conditional').wait_for()
    diagram=timing.locator('svg[aria-label="Magnetic return and one-rate and two-rate fits"]')
    assert diagram.is_visible() and diagram.locator('polyline').count()==2
    assert 0<diagram.locator('circle').count()<=160
    with page.expect_download() as download:
        modal.locator('.preprocessing a[download]').click()
    with zipfile.ZipFile(download.value.path()) as z:
        manifest=json.loads(z.read('manifest.json'))
        d=manifest['relaxation']
        assert manifest['selection']['selected']=='Observed drop'
        assert not d['qualified'] and d['original_tail']['status']=='rejected'
        g=d['mechanical']
        assert g['status']=='conditional' and d['magnetic']['status']=='diagnostic'
        assert len(g['double']['residuals'])==d['observations']
        for label in ('Magnetic return · diagnostic','Signed ruler · conditional','Repeated root',
                      f"Slow rate · {g['double']['slow_per_s']:.4g} 1/s",
                      f"Fast rate · {g['double']['fast_per_s']:.4g} 1/s",
                      f"Total linear damping · {g['coefficient_N_s_m']:.4g} N·s/m"):
            assert label in timing.inner_text(),label
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print('PASS simulated relaxation, original drop, chart, both ruler rates, conditional coefficient and ZIP',flush=True)
    assert not errors,errors
    assert not port.commands,port.commands
    print('PASS no page errors or serial commands',flush=True)


if __name__=='__main__':
    harness.exercise=exercise
    with tempfile.TemporaryDirectory(prefix='vs-m85a-replay-') as tmp:
        harness.run(Path(tmp))
