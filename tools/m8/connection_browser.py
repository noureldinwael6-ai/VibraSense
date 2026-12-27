"""M8.1A. Serve Studio with the M1 loopback harness and a fault-injected DONE buffer."""
from pathlib import Path
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/m1'))
import browser_acceptance as harness


def exercise(page, url, port):
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(20000)
    port.stage = 'DONE'
    fault = threading.Event()
    original = port.write

    def write(raw):
        size = original(raw)
        if fault.is_set() and port.commands[-1][0] == 'STATUS':
            port.buffer[:] = port.buffer.replace(b'|STATUS|', b'|STATUS|broken|')
        return size

    port.write = write

    def wait(selector, text):
        page.wait_for_function(
            '([s,t]) => document.querySelector(s)?.innerText.includes(t)', arg=[selector, text])

    def status():
        result = page.request.get(url + '/api/status').json()
        assert result['connected'] and result['can_recover']
        assert result['device']['capture_id'] == 1000
        return result

    page.goto(url)
    page.click('#device-button')
    page.select_option('#connect-port', 'TEST_ONLY')
    page.locator('[data-act="do-connect"]:visible').first.click()
    page.wait_for_selector('#connect-port', state='hidden')
    page.locator('button.nav-link[data-page="sensor"]').first.click()
    wait('[data-read=bx]', '535')
    assert status()['connection_state'] == 'connected'
    fault.set()
    wait('#top-live', 'Recovering')
    wait('[data-read=bx]', '—')
    wait('#top-live', 'Stale status')
    wait('#main-status', 'Temperature unavailable')
    stale = status()
    assert stale['status_stale'] and stale['device']['xyz'] is None
    assert stale['device']['temp'] is None
    print('PASS connected to recovering to stale, preview hidden, DONE 1000 retained', flush=True)
    fault.clear()
    wait('#main-status', 'XYZ ready')
    wait('[data-read=bx]', '535')
    assert status()['connection_state'] == 'connected'
    port.sensor = False
    wait('#main-status', 'Magnetometer unavailable')
    wait('[data-read=bx]', '—')
    assert status()['sensor_state'] == 'sensor_fault'
    port.sensor = True
    wait('#main-status', 'XYZ ready')
    assert not errors, errors
    commands = [row[0] for row in port.commands]
    assert commands.count('HELLO') == 1 and len(port.threads) == 1
    assert set(commands) <= {'HELLO', 'STATUS', 'CAPS', 'UI'}, commands
    print('PASS live preview restored, sensor fault separate, one handshake and owner, no page errors')


if __name__ == '__main__':
    harness.exercise = exercise
    with tempfile.TemporaryDirectory(prefix='vs-m81a-') as tmp:
        harness.run(Path(tmp))
