import asyncio
import json
import httpx

from app import combine
from domain import Search,job
from indexer import Index,rank_lists
from sources import board,live


def listing(n,title,loc="Pune",source="Employer"):
    return job(title,"Atlas",loc,"Class of 2027. Python SQL API.",f"https://example.org/jobs/{n}",source)


def test_refresh_filters_and_vectors(tmp_path):
    idx=Index(tmp_path/"jobs.db")
    rows=[listing(1,"Graduate backend engineer"),listing(2,"Senior backend engineer"),listing(3,"Backend intern","Berlin")]
    idx.replace("a",rows)
    idx.rebuild_vectors()
    s=Search(q="backend",entry=True,location="Pune",year="2027",strict_year=True)
    assert [j["id"] for j in idx.search(s)]==[rows[0]["id"]]
    idx.failed("a","timeout")
    assert idx.search(s)
    idx.replace("a",rows[1:])
    assert idx.search(s)==[]


def test_fusion_leads_and_duplicates():
    a=listing(1,"Engineer")
    b=job("Engineer","Atlas","Pune","A job",a["url"]+"?utm_source=mail","Adzuna")
    lead=job("Another page","jobs","","Search result","https://example.org/web","Brave Web",kind="web")
    s=Search(q="engineer")
    jobs,leads=combine([rank_lists([[a]],s),rank_lists([[b]],s)],[lead],s)
    assert len(jobs)==1 and jobs[0]["sources"]==["Adzuna","Employer"]
    assert leads==[lead]


def test_public_and_keyed_connectors(monkeypatch):
    for k in ("BRAVE_SEARCH_API_KEY","ADZUNA_APP_ID","ADZUNA_APP_KEY"):
        monkeypatch.setenv(k,"test")
    def handle(req):
        host=req.url.host
        if "greenhouse" in host:
            result={"jobs":[{"title":"Engineer","location":{"name":"India"},"absolute_url":"https://example.org/a"}]}
        elif "lever" in host:
            result=[{"text":"Engineer","hostedUrl":"https://example.org/a","categories":{"location":"Pune"}}]
        elif "ashby" in host:
            result={"jobs":[{"title":"Engineer","jobUrl":"https://example.org/a","location":"India"}]}
        elif "brave" in host:
            assert req.headers["X-Subscription-Token"]=="test"
            result={"web":{"results":[{"title":"Engineer","url":"https://example.org/a"}]}}
        else:
            assert req.url.params["what"]=="engineer"
            result={"results":[{"title":"Engineer","redirect_url":"https://example.org/a"}]}
        return httpx.Response(200,json=result)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle),trust_env=False) as client:
            for provider in ["greenhouse","lever","ashby"]:
                assert len(await board(client,provider,"demo","Demo"))==1
            for provider in ["brave","adzuna"]:
                assert len(await live(client,provider,Search(q="engineer")))==1
    asyncio.run(run())
