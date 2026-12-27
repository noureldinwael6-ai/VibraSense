"""Served M3 operator path using disposable geometry, ruler fixtures and the original archive."""
from pathlib import Path
import json
import sys
import tempfile

BASE=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(BASE/'tools/m1'))
import browser_acceptance as harness

def exercise(page,url,port):
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.goto(url)
    page.locator('a[href="/web/hub.html"]').first.click()
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('44')")
    for input in page.locator('#dimensions input').all():
        key=input.get_attribute('name')
        nums={'mass_g':25,'sphere_diameter_mm':20,'vessel_mm':100,'fill_mm':120,'immersion_mm':65,
              'clearance_mm':40,'mass_u_g':.1,'length_u_mm':.1,'temperature_u_C':.1}
        input.fill(str(nums.get(key,2)) if input.get_attribute('type')=='number' else '5.1' if key=='firmware' else 'Browser fixture')
    for name,number in dict(sensor_mm=0,bottom_mm=3,sensor_height_mm=5,magnet_offset_mm=0,angle=0).items():
        page.locator(f'#placement input[name={name}]').fill(str(number))
    for name in ('sensor_axis','magnet_axis'):
        page.select_option(f'#placement select[name={name}]','up')
    page.locator('textarea[name=loads]').fill('\n'.join(f'{d},{x},{x*7/9.80665}' for d in ('loading','unloading') for x in (5,10,20)))
    page.locator('#rigForm button').click()
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('Setup saved')")
    sid=page.locator('#rig').input_value()
    assert sid.startswith('rig-')
    def expand(label):
        detail=page.locator('details').filter(has=page.get_by_text(label,exact=True)).first
        detail.locator(':scope > summary').click()
    def click(op):
        page.locator(f'button[data-op={op}]').click()
    expand('Import evidence')
    for role,zs in [('training',[-35,-20,-5,15,35]),('holdout',[-25,25])]:
        rows=[dict(z_mm=z,bx_raw=z*15,by_raw=z*2,bz_raw=-z,sd_bx=1,sd_by=1,sd_bz=1,
                   z_u_mm=.1,session='browser '+role,date='2026-12-12') for z in zs]
        page.locator('#archive').set_input_files(dict(name='fixture.json',mimeType='application/json',buffer=json.dumps(rows).encode()))
        page.select_option('#origin','measured')
        page.select_option('#importRole',role)
        page.check('#attest')
        click('preview')
        click('import')
        page.wait_for_function("()=>document.querySelector('[data-op=import]').closest('details').innerText.includes('rows archived')")
    expand('Build, validate and approve a revision')
    click('build')
    page.wait_for_function("()=>document.querySelector('#revision').options.length===1")
    click('report')
    click('approve')
    page.wait_for_function("()=>document.querySelector('#revision').selectedOptions[0].textContent.includes('active')")
    with page.expect_download() as dl:click('export')
    assert len(json.loads(dl.value.path().read_bytes())['sha256'])==64
    expand('Dry baseline and known-fluid campaigns')
    page.locator('a[href="/?campaign=known"]').click()
    page.wait_for_selector('#sample-apparatus')
    assert page.locator('#sample-apparatus').input_value()==sid
    assert page.locator('#sample-mode').input_value()=='known'
    assert not errors,errors
    assert not port.commands
    print('PASS geometry regression, preview, training and held-out import, review, explicit approval, bundle download, guided known-fluid setup; zero serial commands')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='vs-m3-browser-') as home:
        harness.exercise=exercise
        harness.run(Path(home))
