# Build with the pinned, separate Windows build environment.
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_dynamic_libs, copy_metadata

root = Path(SPECPATH).parents[1]
studio = root / 'studio'
files = []
for name in ('web','assets','calibrations','reference_data','archives','engines','app'):
    for p in sorted((studio/name).rglob('*')):
        if p.is_file() and '__pycache__' not in p.parts and p.suffix not in ('.pyc','.nbc','.nbi'):
            # Numba requires the numerical kernel source paths to exist in the frozen installation.
            if name == 'app' and p.suffix == '.py' and '@njit' not in p.read_text(encoding='utf8'):
                continue
            files.append((str(p),p.parent.relative_to(studio).as_posix()))
for package in ('fastapi','pydantic','numba','llvmlite','numpy','scipy','uvicorn','httpx','opentelemetry-api'):
    files.extend(copy_metadata(package))
hidden = collect_submodules('uvicorn') + ['serial.tools.list_ports_windows','app.m2.worker',
    'numba.np.ufunc.workqueue','numba.np.ufunc.omppool','scipy.special._ufuncs',
    'scipy.optimize._minpack','scipy.spatial.transform._rotation']
a = Analysis([str(root/'run_studio.py')],pathex=[str(studio),str(root)],
             binaries=collect_dynamic_libs('llvmlite'), datas=files, hiddenimports=hidden,
             excludes=['tkinter','pytest','playwright','matplotlib','IPython','pandas','sphinx',
                       'scipy.tests','numba.tests','numpy.tests','llvmlite.tests','setuptools._vendor.jaraco.test'])
a.binaries = [item for item in a.binaries if 'tbbpool.' not in item[0]]
pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,[('X utf8',None,'OPTION')],exclude_binaries=True,name='VibraSense',console=True,
          upx=False,strip=False,debug=False)
coll = COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='Windows')
