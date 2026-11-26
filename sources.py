import asyncio
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from domain import job, plain

BOARDS = json.loads(Path(__file__).with_name("boards.json").read_text())


async def board(client, provider, slug, company):
    if provider == "greenhouse":
        r = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",params={"content":"true"})
        rows = r.raise_for_status().json()["jobs"]
        items = [job(x["title"],company,x["location"]["name"],x.get("content"),x["absolute_url"],"Greenhouse",
                     x.get("first_published")) for x in rows]
    elif provider == "lever":
        items = []
        for offset in range(0,20000,100):
            r = await client.get(f"https://api.lever.co/v0/postings/{slug}",params={"mode":"json","limit":100,"skip":offset})
            rows = r.raise_for_status().json()
            for x in rows:
                location = x.get("categories",{}).get("location","")
                if x.get("workplaceType") == "remote":
                    location += " · Remote"
                items.append(job(x["text"],company,location,x.get("descriptionPlain","")+" "+
                                 " ".join(plain(y.get("content","")) for y in x.get("lists",[])),
                                 x["hostedUrl"],"Lever"))
            if len(rows)<100:
                break
        else:
            raise ValueError("Incomplete board pagination")
    else:
        r = await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        rows = r.raise_for_status().json()["jobs"]
        items = [job(x["title"],company,(x.get("location") or "")+(" · Remote" if x.get("isRemote") else ""),
                     x.get("descriptionPlain"),x["jobUrl"],"Ashby",x.get("publishedAt"))
                 for x in rows if x.get("isListed",True)]
    return [j for j in items if j]


def available(provider):
    if provider == "brave":
        return bool(os.getenv("BRAVE_SEARCH_API_KEY"))
    return bool(os.getenv("ADZUNA_APP_ID") and os.getenv("ADZUNA_APP_KEY"))


async def live(client, provider, s):
    if provider == "brave":
        query = " ".join(v for v in [s.q, s.location, "jobs careers", "entry level" if s.entry else "",
                                      "remote" if s.remote else "",s.year] if v)
        r = await client.get("https://api.search.brave.com/res/v1/web/search",
                             params={"q":query[:400],"count":20,"country":os.getenv("BRAVE_COUNTRY","IN")},
                             headers={"X-Subscription-Token":os.environ["BRAVE_SEARCH_API_KEY"]})
        rows = r.raise_for_status().json().get("web",{}).get("results",[])
        # A web snippet is a discovery lead; location and eligibility are unverified.
        return [item for x in rows if (item:=job(x["title"],urlsplit(x["url"]).hostname,"",x.get("description"),
                                                 x["url"],"Brave Web",kind="web"))]
    country = os.getenv("ADZUNA_COUNTRY","in")
    params = {"app_id":os.environ["ADZUNA_APP_ID"],"app_key":os.environ["ADZUNA_APP_KEY"],
              "what":" ".join(filter(None,[s.q,"remote" if s.remote else ""])) or "jobs", "results_per_page":50}
    if s.location:
        params["where"] = s.location.split(",")[0].strip()
    r = await client.get(f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",params=params)
    rows = r.raise_for_status().json()["results"]
    return [item for x in rows if (item:=job(x["title"],x.get("company",{}).get("display_name"),
                    x.get("location",{}).get("display_name"),x.get("description"),x["redirect_url"],"Adzuna",x.get("created")))]
