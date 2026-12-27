"""Result-bound diagnostics. Never replace the selected model or a trial decision."""
import math

from .. import model


def explain(row,u):
    record=u['records'][0]
    source=record.get('inputs') or {}
    profile=u['knowledge']['profile']
    damp=u.get('damping') or {}
    fit=row.get('fit') or {}
    fault=next((item['tip'] for item in u['trial_review']['items'] if item['selected']),None)
    check=dict(decay_per_s=fit.get('decay'),frequency_hz=fit.get('hz'),r2=fit.get('r2'),
               next_step=fault or u['action'],release_s=row.get('release_s'),qualified=False)
    cp=record.get('diagnostic_cP')
    if model.positive(cp):
        target=row.get('reference_cp')
        if row['role']=='standard' and model.positive(target) and row.get('reference_source'):
            check.update(reference_cP=target,comparison_error_pct=100*(cp/target-1))
        check['physics_cP']=(record.get('models') or {}).get('drag_physics_cP')
        # Compare like-for-like V5 harmonic rates only. The full-signal fit
        # and the other decay windows have different definitions.
        beta=source.get('obs_decay')
        omega=source.get('obs_omega')
        if (source.get('obs_path')=='harmonic' and model.positive(beta) and model.positive(omega)
                and source.get('obs_status')=='observable'):
            check.update(decay_per_s=beta,frequency_hz=omega/(2*math.pi),
                         r2=source.get('obs_fit_r2'),half_life_s=math.log(2)/beta,
                         fit_source='Harmonic windows')
            air=profile.get('air_rate')
            water=profile.get('water_rate')
            mu=profile.get('water_mu')
            if (row['role']=='unknown' and model.positive(air) and model.positive(water)
                    and model.positive(mu) and air<water and beta>air
                    and row['raw_sha256'] not in u['knowledge']['water_sha256']
                    and abs(omega/profile['water_omega']-1)<.08):
                # Local slope is a sensitivity check near the measured anchor.
                # No extrapolation to viscous fluids, pooling or identity lookup.
                ratio=(beta-air)/(water-air)
                if .75<=ratio<=1.25:
                    slope=mu/(water-air)
                    check['water_check']=dict(air_per_s=air,water_per_s=water,reference_cP=mu,
                          net_per_s=beta-air,slope_cP_s=slope,comparison_cP=ratio*mu,
                          change_for_001_per_s=.01*slope,
                          note='Historical air and water at their recording conditions. Shared evidence, no independent validation.')
    study=damp.get('calibration_check') or {}
    if not study.get('comparison_cP') and damp.get('research_curve'):
        study=damp['research_curve']
    if study:
        check['standards']=study
        estimate=study.get('comparison_cP')
        if model.positive(estimate) and model.positive(cp):
            discrepancy=abs(estimate/cp-1)
            check['relative_difference']=discrepancy
            if discrepancy>.25:
                check['next_step']='The reference curve and signal model disagree by over 25%. Recheck a nearby independent standard.'
    return check
