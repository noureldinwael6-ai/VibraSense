# Plan calibration checks from two releases

Run **Start VibraSense Dev.bat** and choose **Advanced → History**. Open a saved experiment and [compare two recordings](M8_HISTORICAL_COMPARISON.md). Review their source IDs, conditions and differences. Choose **Plan calibration checks** under the comparison.

The plan covers only these two releases and their associated records. Open **Review setups in Calibration hub** and select the exact setup shown in the plan. Check the other sessions there before scheduling work. The plan never registers a trial, changes a role, updates a threshold or approves a calibration.

## Read the result

- **Shared plan withheld** means the pair cannot support a joint recommendation. Read the reasons and compare each recording separately. Unknown conditions stay unknown. In particular, the archived water batches lack documented temperature and stretch. Preserve both batches and their original files.
- **Advisory calibration plan** shows each registration, batch, acquisition day, role and repeat target. A registration marked eligible can still have a diagnostic role. The release counts here cannot establish that any campaign is complete.
- **Download calibration plan JSON** includes the reviewed comparison, source hashes, limits, campaign or ruler evidence when applicable and steps. The server rechecks the pair and the plan ID before serving the file. If a source, decision, revision or calculation changed, review the original records and compare again. A prior download describes the evidence at that time.

## Signed displacement

Both traces need the same currently approved signed ruler on the same bottom-mounted setup. Expand **How the signed range was chosen** to see the training session, independent positions, applicable range and travel of each recording. Position is in millimetres from equilibrium, positive down.

The planner intersects the two observed travel intervals with the ruler's applicable interval. It moves both ends inward by the reported ruler uncertainty. An empty interval blocks position planning. Within the overlap it splits gaps at training and independent check positions. It suggests up to three interior midpoints, widest gaps first, rounded to 0.1 mm and at least the greater of 0.5 mm and twice the ruler uncertainty from any existing position. The rounding is a planning convention. It does not describe instrument resolution or accuracy.

Check suggested positions in a new independent ruler session, record position uncertainty and retain every outcome outside training. If no distinct midpoint fits, repeat independent checks to assess repeatability. Review a fresh revision after adding evidence. Never apply an old calibration to changed geometry.

## Direct magnetic measurements

Recorded stretch is a condition. Direct magnetic measurements alone cannot supply signed ruler positions. For an empirical profile, only training identities represented by eligible direct releases with feature vectors count toward the displayed minimum of four fluids. The number outside this pair is a lower bound. Check the hub for existing complete campaigns and at least three viscosity levels. Keep diagnostic runs separate.

Check the dry baseline on the same apparatus. Meet each known-fluid stroke target on one acquisition day, with at least five qualifying releases. Reserve an independent fluid identity, batch and day. A training and holdout pair from one batch cannot establish independent validation. For signed displacement, start a separate ruler workflow with at least four training positions and independent intermediate holdouts in another session.

These checks guide planning only. They establish no physical accuracy, sensor identity or viscosity qualification.
