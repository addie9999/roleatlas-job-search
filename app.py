import asyncio
from collections import OrderedDict
from contextlib import asynccontextmanager, suppress
import json
import os
from pathlib import Path
from time import perf_counter, monotonic

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from collector import refresh
from domain import Search, locations, words
from indexer import Index, rank_lists
from sources import available, live

load_dotenv()
ROOT=Path(__file__).parent


@asynccontextmanager
async def lifespan(app):
    app.state.index=Index(os.getenv("ROLEATLAS_DB","data/jobs.db"))
    app.state.http=httpx.AsyncClient(timeout=httpx.Timeout(6,connect=3),limits=httpx.Limits(max_connections=20))
    app.state.cache=OrderedDict()
    app.state.live_gate=asyncio.Semaphore(8)
    async def maintain():
        while True:
            try:
                await refresh(app.state.index)
            except Exception as exc:
                app.state.index.failed("refresh",type(exc).__name__)
            await asyncio.sleep(60*max(5,int(os.getenv("REFRESH_MINUTES","120"))))
    if app.state.index.status()[0]:
        await asyncio.to_thread(app.state.index.rebuild_vectors)
    task=None
    if os.getenv("ROLEATLAS_SYNC","1")!="0":
        task=asyncio.create_task(maintain())
    try:
        yield
    finally:
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await app.state.http.aclose()


app=FastAPI(title="RoleAtlas",lifespan=lifespan)


@app.get("/api/status")
def status():
    count,boards=app.state.index.status()
    return {"indexed":count,"boards":boards,"brave":available("brave"),"adzuna":available("adzuna"),
            "planner":bool(os.getenv("OPENAI_API_KEY"))}


class Goal(BaseModel):
    text:str=Field(min_length=1,max_length=300)


class Plan(BaseModel):
    q:str=Field(max_length=150)
    location:str=Field(max_length=100)
    entry:bool
    remote:bool
    year:str=Field(pattern=r"^(20\d{2})?$")


@app.post("/api/plan")
async def plan(goal:Goal):
    """A constrained tool call extracts explicit constraints; the user sees and can edit each."""
    from fastapi import HTTPException
    key=os.getenv("OPENAI_API_KEY")
    if not key:
        raise HTTPException(503,"Query planner needs an API key.")
    name="search_jobs"
    try:
        r=await app.state.http.post("https://api.openai.com/v1/chat/completions",timeout=12,
            headers={"Authorization":"Bearer "+key},json={"model":os.getenv("OPENAI_MODEL","gpt-4o-mini"),
            "messages":[{"role":"system","content":"Extract only explicit job preferences. q holds role and skills. "
                         "Use empty strings for unknowns. Separate alternative cities with commas. Set entry only for early-career roles."},
                        {"role":"user","content":goal.text}],
            "tools":[{"type":"function","function":{"name":name,"description":"Search available jobs",
                                                   "parameters":Plan.model_json_schema()}}],
            "tool_choice":{"type":"function","function":{"name":name}}})
        fn=r.raise_for_status().json()["choices"][0]["message"]["tool_calls"][0]["function"]
        if fn["name"]!=name:
            raise ValueError("Unexpected tool")
        return Plan.model_validate_json(fn["arguments"])
    except (httpx.HTTPError,KeyError,ValueError,TypeError,IndexError):
        raise HTTPException(502,"Query planner unavailable. Use the search fields.")


async def live_result(provider,s):
    if not available(provider):
        return provider,[],"key required"
    # Cache Adzuna queries briefly. Brave web snippets remain transient.
    key=(provider,s.q,s.location,s.remote,s.entry,s.year)
    cache=app.state.cache
    if provider=="adzuna" and key in cache and monotonic()-cache[key][0]<180:
        return provider,cache[key][1],"cached"
    try:
        async def call():
            async with app.state.live_gate:
                return await live(app.state.http,provider,s)
        rows=await asyncio.wait_for(call(),6)
    except (httpx.HTTPError,TimeoutError,ValueError,KeyError,TypeError):
        return provider,[],"unavailable"
    if provider=="adzuna":
        cache[key]=(monotonic(),rows)
        cache.move_to_end(key)
        if len(cache)>128:
            cache.popitem(last=False)
    return provider,rows,"ready"


def combine(groups,web,s):
    # Fuse the per-source rankings, while retaining all observed source names.
    resolved={}
    signatures={}
    sources={}
    normalized=[]
    for group in groups:
        mapped=[]
        for j in group:
            signature=tuple(" ".join(words(v)) for v in (j["title"],j["company"],locations(j["location"])))
            target=resolved.get(j["id"],j)
            prior=signatures.get(signature)
            if prior and all(signature) and j["source"]=="Adzuna" and prior["source"]!="Adzuna":
                a,b=set(words(prior["description"])),set(words(j["description"]))
                # Require shared description evidence before merging distinct requisition URLs.
                if min(len(a),len(b))>=8 and len(a & b)/min(len(a),len(b))>=.8:
                    target=prior
            signatures.setdefault(signature,target)
            resolved[j["id"]]=target
            mapped.append(target)
            sources.setdefault(target["id"],set()).update(j.get("sources",[j["source"]]))
        normalized.append(mapped)
    combined=rank_lists(normalized,s)
    ids={j["id"] for j in combined}
    leads=[]
    for j in web:
        identity=resolved.get(j["id"],j)["id"]
        if identity in ids:
            sources[identity].add("Brave Web")
        elif j["id"] not in s.hidden:
            leads.append(j)
    for j in combined:
        j["sources"]=sorted(sources[j["id"]])
    return combined,leads


@app.post("/api/search")
async def search(s:Search):
    async def stream():
        start=perf_counter()
        tasks=[asyncio.create_task(live_result(p,s)) for p in ("adzuna","brave") if s.q.strip()]
        try:
            local=await asyncio.to_thread(app.state.index.search,s)
            groups=[local]
            web=[]
            states={"index":"ready","brave":"pending" if tasks else "enter a search",
                    "adzuna":"pending" if tasks else "enter a search"}
            def event(rows,leads,done):
                cards=[{k:v for k,v in row.items() if k!="description"} for row in rows]
                return json.dumps({"jobs":cards,"leads":leads,"providers":states,"done":done,
                                   "ms":round((perf_counter()-start)*1000)})+"\n"
            yield event(local,[],not tasks)
            for i,finished in enumerate(asyncio.as_completed(tasks)):
                provider,rows,state=await finished
                states[provider]=state
                if provider=="brave":
                    web=rows
                else:
                    groups.append(rank_lists([rows],s))
                jobs,leads=combine(groups,web,s)
                yield event(jobs,leads,i+1==len(tasks))
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    return StreamingResponse(stream(),media_type="application/x-ndjson",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})


app.mount("/",StaticFiles(directory=ROOT/"web",html=True),name="web")
