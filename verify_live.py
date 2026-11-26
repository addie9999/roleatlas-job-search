"""Collect live feeds into a temporary database and exercise the UI on that actual index."""
import asyncio
import os
import tempfile
import subprocess
import sys
import time
from statistics import median
from pathlib import Path
import httpx
from collector import refresh
from indexer import Index
from domain import Search
from playwright.sync_api import sync_playwright, expect

with tempfile.TemporaryDirectory() as d:
    db=Path(d)/"live.db"
    idx=Index(db)
    asyncio.run(refresh(idx))
    n,boards=idx.status()
    print(f"Live coverage: {n} unique indexed jobs",flush=True)
    for b in boards:
        print(b["bucket"],b["status"],b["count"],flush=True)
    assert n>0,"No public feeds reachable"
    durations=[]
    for q in ("python backend","marketing","data engineer","machine learning","product design")*5:
        started=time.perf_counter()
        idx.search(Search(q=q))
        durations.append(1000*(time.perf_counter()-started))
    print(f"Live-index retrieval: {n} jobs, 25 calls, median={median(durations):.1f}ms, "
          f"p95={sorted(durations)[23]:.1f}ms",flush=True)
    port=8765
    env=dict(os.environ,ROLEATLAS_DB=str(db),ROLEATLAS_SYNC="0")
    process=subprocess.Popen([sys.executable,"-m","uvicorn","app:app","--port",str(port)],env=env)
    try:
        url=f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                if httpx.get(url+"/api/status",timeout=1).is_success: break
            except httpx.HTTPError:
                pass
            time.sleep(.3)
        with sync_playwright() as p:
            browser=p.chromium.launch()
            page=browser.new_page()
            page.goto(url)
            expect(page.locator(".card").first).to_be_visible(timeout=20000)
            page.locator(".card").first.get_by_role("button",name="Save",exact=True).click()
            page.locator("#saved").click()
            expect(page.locator(".card")).to_have_count(1)
            page.locator("#discover").click()
            page.locator("#q").fill("engineer")
            page.locator("#search button").click()
            expect(page.locator(".card").first).to_be_visible()
            expect(page.locator("#state")).to_contain_text("key required")
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
