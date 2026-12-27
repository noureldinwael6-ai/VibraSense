# Reference catalogue

All comparisons are synthetic. Dynamic viscosity in cP equals mPa·s. Sources refer to the fluids studied by their authors. They are not measurements of a user's bottle or actual tap water. Percentages denote mass fraction. Densities are scenario inputs in kg/m³. Full rows and density assumptions are in references.csv.

* W – [IAPWS SR6-08(2011)](https://iapws.org/public/documents/fKF3T/LiquidWater.pdf), section 3, Eq. 7 and table 5, liquid water at 0.1 MPa. Density rounded for the simulation. Atmospheric reference, not dissolved-solids correction.
* G1 – [Micromachines 12, 940 (2021)](https://www.mdpi.com/2072-666X/12/8/940), appendix table A2. Segur and Oberstar values for glycerol solutions at 20 °C, including 1412 cP for pure glycerol. Densities at 20 °C from this comparison, with linear interpolation for omitted fractions.
* G2 – [VITL application note AN-001](https://discover.gandh.com/hubfs/1001-AN-001-Rev1-Co-mix-Viscosity-Test-Paper.pdf?hsLang=en#page=4), table 2, other glycerol points. The 20 °C pure endpoint uses G1 instead of the rounded 1410 cP here. Outside 20 °C a modeled density factor of 1 − 0.0005(T−20) is used. Compositions and temperatures specify the scenario, not an independently tested mixture.
* S – [Sedimentation, table 5.5](https://www.chem.uwec.edu/chem406_f06/pages/lecture_notes/lect01/sedimentation-vjh.pdf#page=22), sucrose concentrations at 20 °C, paired densities and viscosities.
* O1 – [Absolute Viscosities of Vegetable Oils at Different Temperatures](https://doi.org/10.1155/2014/234583), table 2, experimental means. Oil density assumed 915 − 0.65(T−20). Different samples and sources need not trace one temperature curve.
* O2 – [Baru and commercial oils study](https://www.alice.cnptia.embrapa.br/alice/bitstream/doc/1019622/1/Artigo-Baru-Oil-Sonia.pdf#page=4), commercial sunflower oil at 20 °C, mean 55.4 cP, same approximate density model as O1.
* O3 – [Olsmats & Rennie (2024), Advances in Colloid and Interface Science 326, 103123](https://doi.org/10.1016/j.cis.2024.103123), table 1. Cooking oil viscosities at 22 °C and separate density values at 15 °C as proxies.
* B – [Batista et al.](https://doi.org/10.1590/0104-6632.20180354s20170191), table A.1, Chlorella protothecoides oil and its ethyl biodiesel.
* L – [Sigma-Aldrich Physical Properties of Solvents](https://www.sigmaaldrich.com/deepweb/assets/sigmaaldrich/marketing/global/documents/614/456/labbasics_pg144.pdf), 20 °C or unqualified table entries. Solvents are computational test inputs only.
* L2 – [ACS Omega, 10.1021/acsomega.2c05451](https://doi.org/10.1021/acsomega.2c05451), table 1, ethanol and 2-propanol at 25 °C.
* H – [Oscillating-sphere model, Eqs. 3.1–3.2](https://pmc.ncbi.nlm.nih.gov/articles/PMC2696136/). The ideal small-amplitude expression motivates just the idealized sphere terms. Additional loss assumptions are our synthetic hypotheses. The paper does not validate this apparatus.

The 64 entries count named fluids and mixture compositions. They are not 64 different pure chemicals. No wet handling of solvents or hot oils is suggested.
