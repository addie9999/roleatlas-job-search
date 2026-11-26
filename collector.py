import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

import httpx
from threadpoolctl import threadpool_limits
from sources import board, BOARDS
from domain import job

ROOT=Path(__file__).parent


async def refresh(index):
    gate=asyncio.Semaphore(4)
    async with httpx.AsyncClient(timeout=18,headers={"User-Agent":"RoleAtlas/1.0 job index"}) as client:
        async def one(provider,slug,company):
            bucket=f"{provider}/{slug}"
            try:
                async with gate:
                    items=await asyncio.wait_for(board(client,provider,slug,company),90)
                await asyncio.to_thread(index.replace,bucket,items)
            except (httpx.HTTPError,ValueError,TimeoutError,KeyError,TypeError) as exc:
                await asyncio.to_thread(index.failed,bucket,type(exc).__name__)
        await asyncio.gather(*(one(p,slug,c) for p,companies in BOARDS.items() for slug,c in companies.items()))
    if os.getenv("ROLEATLAS_CRAWL","1")!="0":
        await crawl(index)
    await asyncio.to_thread(index.expire)
    def embed():
        with threadpool_limits(limits=1):
            index.rebuild_vectors()
    await asyncio.to_thread(embed)


async def crawl(index):
    with tempfile.TemporaryDirectory() as tmp:
        output=Path(tmp)/"jobs.jsonl"
        marker=Path(tmp)/"complete"
        proc=await asyncio.create_subprocess_exec(sys.executable,"-m","scrapy","runspider",str(ROOT/"spider.py"),
                  "-O",str(output),"-a","marker="+str(marker),"-s","LOG_LEVEL=ERROR")
        try:
            await asyncio.wait_for(proc.wait(),90)
            if proc.returncode or not marker.exists():
                index.failed("scrapy/python.org","crawl incomplete")
                return
            rows=[job(**json.loads(l)) for l in output.read_text(encoding="utf8").splitlines()]
            index.replace("scrapy/python.org",rows)
        except TimeoutError:
            index.failed("scrapy/python.org","crawl timed out")
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
