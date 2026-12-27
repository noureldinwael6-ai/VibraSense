"""Packaged Qwen transport regression checks. No installed Ollama or hardware required."""
import asyncio
import json
import ssl
from types import SimpleNamespace
from unittest.mock import Mock

import httpcore
import pytest

from app.m5 import runtime
from app.m5.local_ai import AssistantUnavailable, BundledClient
from test_m5_scientist import review, load, EXAMPLE, ID


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    monkeypatch.delenv('VIBRASENSE_OFFLINE', raising=False)
    ai = tmp_path / 'OfflineAI'
    ai.mkdir()
    (ai / 'model.json').write_text('{}')
    monkeypatch.setattr(runtime, 'BUNDLE', tmp_path)
    assistant = SimpleNamespace(ensure=Mock(), close=Mock())
    monkeypatch.setattr(runtime, 'service', assistant)
    monkeypatch.setattr(runtime, 'available_mb', lambda: 4096)
    monkeypatch.setattr(runtime, 'windows_memory', lambda: (7934, 4096, 8192))
    return assistant


@pytest.mark.parametrize('mode', ['normal', 'compact', 'auto_compact', 'digest', 'redirect', 'busy_port'])
def test_packaged_stream(bundle, monkeypatch, mode):
    r = review(load(EXAMPLE))
    calls = []

    def missing_ca(*args, **kwargs):
        raise FileNotFoundError('Frozen SSL policy unavailable')

    monkeypatch.setattr(ssl, 'create_default_context', missing_ca)
    if mode in ('compact','auto_compact'):
        monkeypatch.setattr(runtime, 'available_mb', lambda: 1200)
        monkeypatch.setattr(runtime, 'windows_memory', lambda: (7934, 1200, 8192))
    if mode == 'busy_port':
        bundle.ensure.side_effect = AssistantUnavailable('Private Ollama port 11435 is busy.')

    async def reply(reader, writer):
        try:
            headers = (await reader.readuntil(b'\r\n\r\n')).decode('ascii').splitlines()
            length = next((int(h.split(':')[1]) for h in headers if h.lower().startswith('content-length:')), 0)
            body = await reader.readexactly(length)
            status = '200 OK'
            if headers[0] == 'GET /api/tags HTTP/1.1':
                digest = '0'*64 if mode == 'digest' else runtime.APPROVED
                data = json.dumps({'models':[dict(name=runtime.MODEL, digest=digest, size=12)]})
                if mode == 'redirect':
                    status = '307 Temporary Redirect\r\nLocation: https://example.invalid/'
            else:
                req = json.loads(body)
                calls.append(req)
                plan = json.dumps(dict(result_id=ID, tools=['estimate_damping']))
                data = '\n'.join(json.dumps(dict(message=dict(content=s), done=done, eval_count=18))
                                 for s, done in [(plan[:5], False), (plan[5:], True)])
            payload = data.encode()
            writer.write(f'HTTP/1.1 {status}\r\nContent-Length: {len(payload)}\r\n\r\n'.encode() + payload)
            await writer.drain()
        finally:
            writer.close()

    async def exercise():
        # Intercept the exact private destination before connecting to a temporary listener.
        server = await asyncio.start_server(reply, '127.0.0.1', 0)
        original = httpcore.AsyncConnectionPool.stream
        def local(pool, method, url, **options):
            assert (method, url) in {('GET', 'http://127.0.0.1:11435/api/tags'),
                                     ('POST', 'http://127.0.0.1:11435/api/chat')}
            return original(pool, method, url.replace(':11435/', f':{server.sockets[0].getsockname()[1]}/'), **options)
        monkeypatch.setattr(httpcore.AsyncConnectionPool, 'stream', local)
        async with server:
            return [e async for e in runtime.select_tools(r, ID, '', compact=mode=='compact')]

    events = asyncio.run(exercise())
    bundle.ensure.assert_called_once_with(runtime.MODEL, enabled=True, strict_offline=False)
    bundle.close.assert_called_once()
    assert not runtime._slot.locked()
    if mode in ('digest', 'redirect', 'busy_port'):
        assert not calls and events[-1]['event'] == 'fallback'
        if mode == 'busy_port':
            assert '11435' in events[-1]['message']
        return
    assert [e['event'] for e in events] == ['progress', 'selection']
    assert events[-1]['cards'] == {'estimate_damping':r.call('estimate_damping')}
    assert events[-1]['digest'] == runtime.APPROVED
    assert calls[0]['options']['num_ctx'] == (2048 if mode in ('compact','auto_compact') else 4096)
    assert calls[0]['keep_alive'] == 0 and calls[0]['options']['num_gpu'] == 0


@pytest.mark.parametrize('mode', ['retry', 'low_ram', 'low_commit', 'strict', 'capture'])
def test_retry_admission(bundle, monkeypatch, mode):
    from app import device
    # At 1200 MiB the current launcher retries automatically (covered above).
    free = runtime.COMPACT_FREE-1 if mode in ('low_ram','retry') else 1200
    monkeypatch.setattr(runtime, 'available_mb', lambda: free)
    monkeypatch.setattr(runtime, 'windows_memory', lambda: (7934, free, 3000 if mode == 'low_commit' else 8192))
    if mode == 'strict':
        monkeypatch.setenv('VIBRASENSE_OFFLINE', '1')
    if mode == 'capture':
        monkeypatch.setattr(device, 'DEVICE', SimpleNamespace(busy=True))
    async def check():
        return [e async for e in runtime.select_tools(None, ID, '', compact=mode!='retry')]
    event, = asyncio.run(check())
    assert event['event'] == 'fallback'
    assert not event.get('compact_retry', False)
    bundle.ensure.assert_not_called()


def test_private_endpoint_only():
    async def check():
        for pair in [('GET','/api/chat'), ('POST','/api/pull'), ('GET','https://example.invalid/')]:
            with pytest.raises(ValueError):
                async with BundledClient(1).stream(*pair):
                    pytest.fail('Unexpected request')
    asyncio.run(check())


def test_catalog_and_delayed_inventory(tmp_path,monkeypatch):
    import hashlib
    from app.m5 import local_ai
    ai=tmp_path/'OfflineAI'
    manifest=ai/'models/manifests/registry.ollama.ai/library/qwen3.5/0.8b'
    manifest.parent.mkdir(parents=True)
    doc=dict(config=dict(digest='sha256:a',size=2),layers=[dict(digest='sha256:b',size=3)])
    manifest.write_text(json.dumps(doc))
    digest=hashlib.sha256(manifest.read_bytes()).hexdigest()
    service=local_ai.LocalAssistant(tmp_path)
    with pytest.raises(AssistantUnavailable,match='changed'):
        service._catalog(ai,'0'*64)
    with pytest.raises(AssistantUnavailable,match='incomplete'):
        service._catalog(ai,digest)
    (ai/'models/blobs').mkdir()
    (ai/'models/blobs/sha256-a').write_bytes(b'12')
    (ai/'models/blobs/sha256-b').write_bytes(b'123')
    service._catalog(ai,digest)
    service.child=Mock()
    service.child.poll.return_value=None
    tag=dict(name=runtime.MODEL,digest=digest,size=5)
    service.tags=Mock(side_effect=[OSError(),[],[tag],[dict(tag,remote_model='x')],[dict(tag,digest='bad')]])
    monkeypatch.setattr(local_ai,'time',SimpleNamespace(monotonic=lambda:0,sleep=lambda _:None))
    try:
        service._verified_inventory(runtime.MODEL,digest)
        for _ in range(2):
            with pytest.raises(AssistantUnavailable,match='unverified'):
                service._verified_inventory(runtime.MODEL,digest)
        service.tags=Mock(return_value=[])
        clock=iter([0.,1.,4.])
        monkeypatch.setattr(local_ai.time,'monotonic',lambda:next(clock))
        with pytest.raises(AssistantUnavailable,match='cannot read'):
            service._verified_inventory(runtime.MODEL,digest)
    finally:
        service.child=None
