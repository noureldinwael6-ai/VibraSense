"""One-time static extraction from the M0 hash index. Never import archive modules."""
import csv, json, zipfile, pathlib, hashlib
base=pathlib.Path(__file__).resolve().parents[2]
root=base.parent/'Data and sheets'
assets=json.loads((base/'evidence/m0/research_assets.json').read_bytes())
out=base/'studio/engines/mathlab'
out.mkdir(parents=True,exist_ok=True)
sources={}
def read(n,twin=False):
    z=next(k for k in assets if ('Digital_Twin' if twin else 'Laboratory_Core') in k)
    m=next(m for m in assets[z] if m['path'].split('/',1)[1]==n)
    with zipfile.ZipFile(root/z) as f:
        v=f.read(m['path'])
    assert hashlib.sha256(v).hexdigest()==m['sha256']
    sources[n]={'archive':z,'member':m['path'],'sha256':m['sha256']}
    return v

def code(n):
    return read(n+'.py').decode('utf-8-sig')

def save(name,src):
    clean='\n'.join(l.rstrip() for l in src.strip().splitlines())
    (out/name).write_text('"""Selected MathLab Core functions. Origin and revisions in tools/m2/import_research.py."""\n'+clean+'\n',encoding='utf8',newline='\n')

# Remove script drivers, global directory creation, historical table reads and unused libraries.
s=code('methods')
save('methods.py', 'import numpy as np\nfrom scipy.signal import savgol_filter\nfrom scipy.ndimage import median_filter\nfrom numba import njit,prange\n'+s[s.index('DT=.05'):s.index('def feature_knn')].replace('@njit(parallel=True)','@njit(cache=True)').replace('@njit\n','@njit(cache=True)\n'))
s=code('model')
c=code('current_model')
save('forward.py','import numpy as np\nfrom numba import njit,prange\n'+s[s.index('PARAM_NAMES='):s.index('def cheng')]+s[s.index('def kernel'):s.index('def sensor')]+c[c.index('def profile_params'):c.index('def describe')]+c[c.index('def interp_library'):])
s=code('direct_physics')
s=s[s.index('MU=np.geomspace'):s.index('def main')].replace('def physical_grid(z,v,hist,p,rho,A):','def physical_grid(z,v,hist,p,rho,A,MU=MU,profiles=False):').replace('    return MU[np.argmin(weak0)]','    if profiles: return weak0,weak1,energy_loss\n    return MU[np.argmin(weak0)]')
s=s.replace('profiles=False):','profiles=False,alternative=False):').replace(
    '    # Actual forces', '    if alternative: corr=1+.15*Re**.687+.42*Re/24/(1+42500/np.maximum(Re,1e-12)**1.16)\n    # Actual forces')
save('direct.py','import numpy as np\nfrom scipy.signal import savgol_filter,fftconvolve\nfrom scipy.ndimage import median_filter\n'+s)
s=code('benchmark')
save('scoring.py','import numpy as np\nfrom numba import njit,prange\nfrom scipy.special import logsumexp\n'+(s[s.index('@njit'):s.index('def prep')]+s[s.index('def p_quantile'):s.index('def reference_weights')]).replace('@njit(parallel=True)','@njit(cache=True)').replace('@njit\n','@njit(cache=True)\n'))
s=code('calibrate')
save('calibrate.py','import numpy as np\nfrom scipy.optimize import least_squares\nfrom .forward import simulate,profile_params\n'+s[s.index('LOW=np'):s.index('def main')].replace('refs.iterrows()', 'enumerate(refs)').replace('refs.stroke_mm.to_numpy()', 'np.array([r.stroke_mm for r in refs])'))
s=code('estimate')
# Keep exact conditional forward construction for golden comparison, no CLI or pandas.
save('conditional.py','import numpy as np\nfrom .forward import simulate,profile_params,magnetic\n\ndef library(mu,p,rho,A):\n    '+s[s.index('pp=[profile_params'):s.index('        if len(refs)==3:')].replace('\n        ','\n    ')+'    return U,B,rhos,amps')
for name in ('capture.csv','metadata.json','fitted_profile.json','estimate_output.json'):
    (out/name).write_bytes(read('example/'+name))
for path,twin in [('current/inverse_ensemble.npz',True),('data/wave_bank.npz',False)]:
    read(path,twin)
(out/'origins.json').write_text(json.dumps(sources,indent=2),encoding='utf8')
fixture=base.parent/'Vibrasense full app/tests/fixtures/final4'
gold=base/'studio/tests/golden'
gold.mkdir(exist_ok=True)
for item in json.loads((base/'evidence/m0/recorded_replay.json').read_bytes()):
    data=(fixture/item['file']).read_bytes()
    assert hashlib.sha256(data).hexdigest()==item['sha256']
    (gold/item['file']).write_bytes(data)
(gold/'native.json').write_bytes((base/'evidence/m0/recorded_replay.json').read_bytes())
