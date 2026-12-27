"""Supervised CPU smoke test with the fixed synthetic case and real loopback Ollama."""
import asyncio
import json
from pathlib import Path
import sys
import time

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'studio'))
from app.m2.capture import EXAMPLE, load
from app.m2.registry import compare
from app.m5 import runtime
from app.m5.analyst import Review


async def probe():
    data = compare(load(EXAMPLE))
    review = Review('analysis', data, None, 'Why do the mathematical models disagree?')
    start = time.perf_counter()
    report = review.report()
    print('Synthetic input', data['sha256'], 'gate', review.gate, flush=True)
    print('Studio report ms', round(1000*(time.perf_counter()-start), 2), list(report), flush=True)
    free = runtime.available_mb()
    print('Free MiB', free, 'normal admission threshold MiB', runtime.MIN_FREE, flush=True)
    print('Supervised single CPU call, context 4096, two threads, immediate unload', flush=True)
    body = runtime.request_body(review, data['sha256'][:32], '')
    print('Prompt bytes', len(body['messages'][1]['content'].encode()), flush=True)
    start = time.perf_counter()
    last = None
    minimum = free
    async with httpx.AsyncClient(base_url=runtime.LOCAL, trust_env=False, follow_redirects=False,
                                 timeout=runtime.TIMEOUT) as client:
        print('Ollama', (await client.get('/api/version')).json()['version'], flush=True)
        async with asyncio.timeout(runtime.TIMEOUT):
            async for event in runtime.ollama(client, review, data['sha256'][:32], ''):
                minimum = min(minimum, runtime.available_mb())
                if last is None:
                    print('First event seconds', round(time.perf_counter()-start, 3))
                last = event
    print('Elapsed seconds', round(time.perf_counter()-start, 3), 'minimum observed available MiB', minimum)
    if not last or last['event'] != 'selection':
        raise RuntimeError('No validated selection from the installed model.')
    print('PASS actual loopback inference', json.dumps({k:v for k,v in last.items() if k != 'cards'}),
          'tools', list(last['cards']))


if __name__ == '__main__':
    asyncio.run(probe())
