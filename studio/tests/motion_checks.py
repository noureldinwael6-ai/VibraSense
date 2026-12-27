"""Run from studio with python -B tests/motion_checks.py [path to mock executable]."""
import os,sys,tempfile,pathlib,subprocess,unittest,asyncio,math,json,time,csv,hashlib
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
profile=tempfile.TemporaryDirectory()
os.environ['VIBRASENSE_DATA_DIR']=profile.name
os.environ['VIBRASENSE_OFFLINE']='1'
import numpy as np
from app import motion,storage
from app.device import DeviceManager
from app.motion_review import MotionReview,review_stream
from app.m5.runtime import request_body,checked_calls
from engines.mathlab import banks

binary=sys.argv.pop() if len(sys.argv)>1 and not sys.argv[-1].startswith('-') else None
storage.init()

class MockPort:
    """Pipe VS5 requests through the C++ sketch with mock registers and a simulated clock."""
    def __init__(self,exe):
        self.p=subprocess.Popen([exe,'pipe'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        self.data=b''
        self.fail=False
    def write(self,command):
        if self.fail and b'|GET|' in command and b'|80|40' in command:
            raise OSError('simulated interruption')
        self.p.stdin.write(command)
        self.p.stdin.flush()
        while True:
            line=self.p.stdout.readline()
            if not line:raise OSError('Mock board exited')
            if line==b'#\n':break
            self.data+=line
        return len(command)
    @property
    def in_waiting(self):return len(self.data)
    def read(self,n):
        data,self.data=self.data[:n],self.data[n:]
        return data
    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=3)
        self.p.stdout.close()

def trace(release=10.1,field=4300,sgn=-1,shake=.055):
    rng=np.random.default_rng(17)
    result=[]
    for i in range(3000):
        t=i*.01
        d=t-release
        y=(shake*math.cos(11*t) if t<4 else (t-4)/3 if t<7 else
           1+.02*math.sin(16*t) if d<0 else math.exp(-.45*d)*math.cos(11*d))
        xyz=(np.array([320,450,-16000])+sgn*field*y*np.array([.20,-.16,1])+rng.normal(0,6,3))
        result.append([i,10000*i,*map(int,xyz),1,1])
    return result

def evaluate(rows,**changes):
    m=dict(reason='MOTION_DONE',stretch_mm=12,temp_start=24,temp_end=24.25)
    m.update(changes)
    return motion.analyze(dict(method='direct',kind='unknown',density=1000),m,rows)

class MotionTests(unittest.TestCase):
    def test_moving_rest_close_field_and_timing(self):
        for s,r in [(-1,8.4),(1,10.3),(-1,13.2)]:
            rows=trace(r,sgn=s)
            rows[150][-2:]=[0,0]
            rows[422][-2:]=[0,2]
            rows[1890][4]=25670
            saved=motion.fingerprint(rows)
            f,a,ok,_=evaluate(rows)
            m=a['motion']
            self.assertEqual(saved,motion.fingerprint(rows))
            self.assertFalse(ok)
            self.assertTrue(m['usable'],m)
            self.assertLess(abs(m['release_s']-r),.075)
            self.assertLess(abs(m['rest_xyz'][2]+16000),35)
            self.assertAlmostEqual(f['frequency_hz'],11/(2*math.pi),delta=.05)
            self.assertAlmostEqual(f['magnetic_decay_index_per_s'],.45,delta=.045)
            self.assertIsNone(m['physical_cP'])
    def test_jittered_phases(self):
        rng=np.random.default_rng(145)
        errors=[]
        for i in range(60):
            t=np.cumsum(np.clip(rng.normal(.01,.0006,3000),.006,.015))
            w=2*np.pi*rng.uniform(1.2,2.2)
            release=rng.uniform(8,13)
            tremor=rng.uniform(.005,.04)
            y=np.where(t<4,rng.uniform(.02,.095)*np.sin(w*t+i),
                       np.where(t<7,(t-4)/3,np.where(t<release,1+tremor*np.cos(17*t),
                       np.exp(-rng.uniform(.2,1.7)*(t-release))*np.cos(w*(t-release)))))
            axis=rng.normal(size=3)
            axis/=np.linalg.norm(axis)
            b=axis[None,:]*rng.uniform(1300,6300)*y[:,None]+[-100,500,-16000]+rng.normal(0,7,(3000,3))
            valid=rng.random(len(t))>.017
            out={}
            result=motion.phases(t[valid],b[valid],out)
            self.assertFalse(isinstance(result,str),str(result)[:80])
            errors.append(abs(out['release_s']-release))
        self.assertLess(max(errors),.05)
        print('Synthetic onset absolute error in seconds (median, p95, max)',np.quantile(errors,[.5,.95,1]))
    def test_no_false_release(self):
        for rows in [trace(50),trace(field=0),trace(field=4),trace(shake=.58)]:
            m=evaluate(rows)[1]['motion']
            self.assertFalse(m['usable'],m)
            self.assertNotIn('release_s',m)
    def test_gaps_clipping_bad_clock_and_invalid(self):
        for fault in ('outage','clip','clock','absent','rail','gap_at_release'):
            rows=trace()
            if fault=='outage':
                for r in rows[1200:1230]:r[-1]=0
            if fault=='gap_at_release':
                for r in rows[996:1020]:r[-1]=2
            if fault=='clip':rows[920][-2:]=[3,3]
            if fault=='rail':rows[1050][4]=-32768
            if fault=='clock':rows[22][1]=rows[21][1]
            if fault=='absent':
                for r in rows:r[-1]=2
            m=evaluate(rows)[1]['motion']
            self.assertFalse(m['usable'],(fault,m))
            self.assertNotIn('virtual',m)
    def test_no_fabricated_conditions(self):
        for k in ({'reason':'MOTION_STOP'},{'unbound':True},{'operator_cancelled':True}):
            self.assertFalse(evaluate(trace(),**k)[1]['motion']['usable'])
        with patch.object(banks,'load',side_effect=OSError('missing bank')):
            m=evaluate(trace())[1]['motion']
            self.assertTrue(m['usable'])
            self.assertIn('missing bank',m['virtual']['rows'][0]['note'])
    def test_shape_only_and_grid_support(self):
        try:b=banks.load()
        except ValueError as exc:self.skipTest(str(exc))
        m=evaluate(trace(),stretch_mm=None,temp_end=-999)[1]['motion']
        self.assertTrue(m['usable'])
        self.assertIsNone(m['measured_mm'])
        self.assertIn('rms',m['virtual']['rows'][0])
        self.assertNotIn('nearest_cP',m['virtual']['rows'][0])
        e=dict(kind='known',density=float(b['rho'][2]),reference_cp=10)
        v=motion.virtual(b['t'],b['magnetic'][0,2,2,28],e,float(b['amp'][2]),24)
        self.assertAlmostEqual(v['rows'][0]['rms'],0,places=5)
        self.assertAlmostEqual(v['rows'][0]['nearest_cP'],b['mu'][28])
        self.assertIn('note',v['rows'][1])
    def test_bottom_coverage_and_unknown_stroke(self):
        case=next(x for x in motion.release_library()['cases'] if x['stroke_mm']==30 and x['temperature_C'])
        sample=dict(density=case['true_density'])
        report=motion.bottom_coverage(sample,30,case['temperature_C'])
        self.assertGreater(report['counts'][case['geometry_hypothesis']],0)
        self.assertEqual(motion.bottom_coverage(sample,None,case['temperature_C'])['counts'],{})
        self.assertEqual(motion.bottom_coverage(sample,30,None)['counts'],{})

    def test_five_repeats_and_one_excluded(self):
        eid=storage.create_experiment(dict(kind='unknown',density=1000,name='five sensor fixtures'))['id']
        with patch.object(motion,'virtual',return_value={'rows':[]}):
            for i,r in enumerate([9.7,10.0,10.3,11.1,9.1,50]):
                rows=trace(r)
                result=evaluate(rows)
                storage.save_trial(eid,'physical',dict(reason='MOTION_DONE'),rows,*result,900+i)
        review=MotionReview(eid)
        self.assertEqual(len(review.history),6)
        self.assertEqual(sum(t['usable'] for t in review.history),5)
        self.assertIn('Frequency median, n=5',str(review.call('estimate_damping')))
        self.assertEqual(sum(t['accepted'] for t in storage.list_trials(eid)),0)
        self.assertTrue(request_body(review,review.ident,'')['stream'])
    def test_bad_firmware_refused(self):
        d=DeviceManager()
        with self.assertRaisesRegex(ValueError,'MOTION1'):d.start_motion('missing')
        d.owner.shutdown()
        d.analysis.shutdown()

@unittest.skipUnless(binary,'Supply the mock executable to run integrated transfer tests')
class InstrumentTests(unittest.TestCase):
    def setUp(self):
        # A new deterministic test board repeats the same boot and capture IDs.
        self.sandbox=tempfile.TemporaryDirectory()
        self.addCleanup(self.sandbox.cleanup)
        # Drop sqlite connection cycles before deleting the Windows temp folder.
        import gc
        self.addCleanup(gc.collect)
        home=patch.object(storage,'HOME',pathlib.Path(self.sandbox.name))
        home.start()
        self.addCleanup(home.stop)
        storage.init()
        self.port=MockPort(binary)
        self.d=DeviceManager()
        with patch('app.device.open_port',return_value=self.port):
            self.d.connect('TEST-ONLY')
        self.eid=storage.create_experiment(dict(kind='known',name='mock',density=1000,reference_cp=4,
                                                reference_source='software fixture'))['id']
    def tearDown(self):
        self.d.owner.shutdown()
        self.d.analysis.shutdown()
        self.port.close()
    def wait(self):
        deadline=time.monotonic()+20
        while self.d.busy and time.monotonic()<deadline:time.sleep(.02)
        self.assertFalse(self.d.busy)
        return self.d.state()
    def test_end_to_end(self):
        self.d.start_motion(self.eid,12)
        st=self.wait()
        self.assertEqual(st['phase'],'connected',st['last_error'])
        t=storage.get_trial(st['last_trial'])
        self.assertFalse(t['accepted'])
        self.assertTrue(t['analysis']['motion']['usable'],t['reason'])
        from app.m2.capture import load_trial
        from app.m2.processing import process
        cap,hashes=load_trial(t)
        self.assertEqual(hashes,t['analysis']['input_sha256'])
        self.assertTrue(cap.meta['inferred_references'])
        self.assertIn('FIELD_RANGE',process(cap)['flags'])
        meta=json.loads((pathlib.Path(t['folder'])/'metadata.json').read_bytes())
        for key in ('eq','held','eq_sd','held_sd'):self.assertIsNone(meta[key])
        self.assertEqual(meta['onset'],-1)
        self.assertEqual(meta['stretch_mm'],12)
        path=pathlib.Path(t['folder'])/'raw.csv'
        with path.open() as file:rows=list(csv.reader(file))
        self.assertEqual(len(rows),3001)
        self.assertEqual(rows[166][-1],'0')
        self.assertEqual(rows[1200][-1],'2')
        self.assertLess(int(rows[901][4]),-18000)
        with self.assertRaises(ValueError):storage.set_trial_acceptance(t['id'],True,'test')
        self.d.start_motion(self.eid)
        self.d.cancel()
        self.wait()
        review=MotionReview(self.eid)
        self.assertEqual(len(review.history),2)
        self.assertEqual(sum(r['usable'] for r in review.history),1)
        body=request_body(review,review.ident,'')
        self.assertIn('synthetic shape',body['messages'][1]['content'])
        with self.assertRaises(ValueError):
            checked_calls('{"result_id":"wrong","tools":["estimate_damping"]}',review,review.ident)
        async def events():
            return [json.loads(r)['event'] async for r in review_stream(self.eid,True)]
        self.assertEqual(asyncio.run(events()),['report','fallback'])
        # A different device boot with the same capture ID is not an archived buffer.
        old=dict(self.d.last_status)
        self.d.identity['boot_id']='999888777'
        self.assertIsNone(self.d._saved_buffer(old))
        path.write_text(path.read_text().replace('-158', '-157'))
        self.assertFalse(MotionReview(self.eid).history[0]['usable'])
    def test_interrupted_transfer(self):
        self.port.fail=True
        self.d.start_motion(self.eid,12)
        self.assertEqual(self.wait()['phase'],'capture_failed')
        with self.assertRaisesRegex(ValueError,'Protect'):self.d.start_motion(self.eid)
        self.port.fail=False
        self.d.recover(self.eid)
        st=self.wait()
        self.assertEqual(st['phase'],'connected',st['last_error'])
        self.assertEqual(len(storage.list_trials(self.eid)),1)
        self.assertEqual(self.d.recover(self.eid)['status'],'already_saved')

if __name__=='__main__':
    unittest.main()
