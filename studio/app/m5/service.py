"""Stream a deterministic answer first, then optional validated local tool selections."""
import asyncio
from contextlib import aclosing
import json
import threading
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .analyst import Review
from .runtime import select_tools
from .sources import load_result

router = APIRouter(prefix='/api/scientist')
_work = threading.BoundedSemaphore(2)


class Question(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    kind: Literal['analysis', 'twin', 'calibration']
    id: str = Field(pattern=r'^[0-9a-f]{32}$')
    question: str = Field(min_length=1, max_length=360)
    previous: str = Field(default='', max_length=360)
    local_model: bool = False
    compact_model: bool = False
    refit: bool = False


def prepare(req):
    if not _work.acquire(blocking=False):
        raise HTTPException(409, 'Another review is running. Please retry shortly.')
    try:
        d, setup, digest = load_result(req.kind, req.id)
        if req.refit and req.kind != 'analysis':
            raise ValueError('Refitting requires an analysis record.')
        review = Review(req.kind, d, setup, req.question, req.refit)
        report = dict(event='report', id=req.id, kind=req.kind, sha256=digest, setup=setup,
                      raw_sha256=d.get('raw_sha256'), references=d.get('reference_hashes', []),
                      gate=review.gate, origin=review.origin, cards=review.report())
        return review, report
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (KeyError, TypeError, OSError) as exc:
        raise HTTPException(400, 'Cannot verify the selected evidence. Reopen the original result.') from exc
    finally:
        _work.release()


def line(event):
    return json.dumps(event, allow_nan=False, ensure_ascii=False) + '\n'


@router.post('/ask')
async def ask(req: Question):
    review, report = await asyncio.to_thread(prepare, req)

    async def stream():
        yield line(report)
        if req.local_model:
            async with aclosing(select_tools(review, req.id, req.previous, compact=req.compact_model)) as events:
                async for event in events:
                    yield line(event)

    return StreamingResponse(stream(), media_type='application/x-ndjson',
                             headers={'Cache-Control': 'no-store'})
