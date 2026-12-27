"""Served M8.3A geometry checks. Synthetic dimensions in a disposable Studio profile."""
import gc
import json
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    from test_m3_calibration import geometry
    errors=[]
    page.on('pageerror',lambda error:errors.append(str(error)))
    page.set_default_timeout(45000)
    sample=geometry()
    del sample['gap_mm']
    sample.update(sensor_mount='bottom',sensor_mm=6,bottom_mm=3,sensor_height_mm=5,
                  angle=0,magnet_offset_mm=2,magnet_axis='up',sensor_axis='up')
    saved=page.request.post(url+'/api/calibration-hub/setup',data=sample)
    assert saved.ok,saved.text()
    page.goto(url+'/web/twin.html')
    view=page.locator('#view')
    def done():
        page.wait_for_function("()=>!document.getElementById('run').disabled")
        assert page.locator('#json').is_visible(),(page.inner_text('#status'),errors)
    def check(name,mode):
        page.locator('#'+('orbit' if mode=='3d' else 'section')).click()
        info=view.evaluate("""c=>{
            const [x,y]=JSON.parse(c.dataset.sensor);
            const pixel=c.getContext('2d').getImageData(Math.round(x),Math.round(y),1,1).data;
            return [c.dataset.mount,x,y,...JSON.parse(c.dataset.base),...pixel.slice(0,3)];
        }""")
        mount,x,y,bx,by,r,g,b=info
        assert 0<x<800 and 0<y<390 and g>r+60 and b>r+50,info
        if name=='side':
            assert mount=='side' and x>bx+30 and y<by,info
        else:
            assert mount=='bottom' and y>by+1,info
            assert abs(x-bx)<.01 if name=='center' else x>bx+3,info
        view.screenshot(path=str(output/(name+'-'+mode+'.png')))
        print('PASS',name,mode,'sensor and outer base in canvas pixels',*[round(v,2) for v in info[1:5]])
    done()
    for mode in ('2d','3d'):check('center',mode)
    page.select_option('#setup',saved.json()['id'])
    offset=page.locator('[name=sensor_mm]')
    assert offset.is_disabled() and offset.input_value()=='6'
    page.locator('#run').click()
    done()
    assert '61.29 mm' in page.inner_text('#diagnostics')
    for mode in ('2d','3d'):check('offset',mode)
    page.select_option('#setup','')
    assert offset.is_enabled() and offset.input_value()=='0'
    legacy={'version':'M4.1','config':dict(sensor_mm=50,sensor_z_mm=4,angle=0,seconds=2)}
    page.locator('#restore').set_input_files(dict(name='old.json',mimeType='application/json',
                                                 buffer=json.dumps(legacy).encode()))
    page.wait_for_function("()=>document.getElementById('status').textContent.includes('Scenario loaded')")
    assert page.locator('[name=sensor_mount]').input_value()=='side'
    page.locator('#run').click()
    done()
    for mode in ('2d','3d'):check('side',mode)
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS measured geometry lock, manual restoration, M4.1 side import and no serial commands')


if __name__=='__main__':
    output=Path(sys.argv[1])
    output.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='vs-m83a-browser-') as home:
        harness.exercise=exercise
        try:
            harness.run(Path(home))
        finally:
            # Release the virtual-bank memory maps before Windows removes the test profile.
            from app.m3 import virtual
            virtual.mapped.cache_clear()
            gc.collect()
