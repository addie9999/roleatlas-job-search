# RoleAtlas

Search employer boards, job aggregators and the open web from one FastAPI application. An indexed response streams first. Live sources run concurrently and update the same results view. Search by role, preferred skills, location, remote work, early-career status and graduation year. Open a result to apply on its source site.

## Start

Use Python 3.11+ with SQLite FTS5. From the repository root:

```sh
python -m venv .venv
# Activate the environment, then:
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**. The first start builds the on-disk job index in the background. Watch **Search sources** for board-level counts and refresh status. Try **backend** with **Bengaluru, Pune**, then add **Early career** to require explicit evidence. Remove filters to browse globally. Saved jobs, preferences and hidden IDs persist in the current browser. Saving jobs can prioritize shared title skills on later searches. Explicit preferred skills override that default.

## Source coverage

| Source | How RoleAtlas uses it | Setup |
| --- | --- | --- |
| Greenhouse, Lever, Ashby | Fetch public employer boards directly. Normalize titles, employers, cities, descriptions and canonical URLs. | 16 board configurations in [boards.json](boards.json). Add an employer's public board slug to expand coverage. |
| Python.org Jobs | A Scrapy spider reads up to five listing pages per refresh, observes robots.txt, uses AutoThrottle and limits requests per domain. | Enabled by default. Set `ROLEATLAS_CRAWL=0` to disable. |
| Adzuna | Retrieve up to 50 results per query, filter them locally, merge into the ranked job list and preserve the source link. | Set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`. Country defaults to India. |
| Brave Search | Search the broader web and attach matching source URLs to known listings. Other results appear under **Discover on the web**, where job status and eligibility are unverified. | Set `BRAVE_SEARCH_API_KEY`. Country defaults to India. |

Copy `.env.example` to `.env` for optional keys, then restart. Provider keys stay on the server. Live services receive the search terms and relevant constraints. Brave responses are transient. Adzuna results are cached in process for three minutes. Source quotas and provider terms apply. Adzuna queries the first supplied city when multiple cities are entered. Indexed search applies all listed alternatives.

## Retrieval and freshness

- SQLite FTS5 ranks field-weighted keywords. A small alias dictionary expands terms such as *SDE*. A TF-IDF and truncated SVD model learns dense vectors from the current corpus. The engine fuses the keyword and vector rankings using reciprocal rank fusion, then applies a bounded preference boost. These local embeddings need no model download.
- Location and eligibility filters apply to structured listings. Early career requires explicit evidence in the title or description. Graduation year defaults to allowing unspecified listings with a visible label. Switch on **Confirmed year only** for strict matching. Geographic and eligibility extraction are text-based and can miss phrasing.
- Employers refresh every two hours while the service runs. A successful feed snapshot removes disappeared listings. A failed fetch keeps the previous snapshot for up to 72 hours, checked during refresh. Relative ranking favors agreement between sources. Canonical links remove tracking duplicates. Cross-postings with different links merge only when the employer, title and location match and descriptions provide supporting overlap.
- A source timeout leaves other results usable. The UI reports observed response time and source state. Search returns up to 60 job cards by default. The API accepts up to 200.
- Add `OPENAI_API_KEY` to enable the optional natural-language planner. It calls a single schema-validated search tool and populates visible query controls. It receives the entered goal. Browser preference memory and deterministic matching work independently of it.

## Run the evaluation

```sh
python -m pip install pytest
python -m pytest -q
python evaluate.py
```

The evaluation compares keyword and hybrid rankings on four labelled queries and eight synthetic postings using nDCG@5. It measures local median and p95 retrieval latency. This small regression set cannot establish ranking superiority on real applicants. GitHub Actions also collects actual public listings into a temporary database, reports the count and timings for 25 queries, and checks search and save in Chromium. Keyed connectors are tested with simulated provider responses. The live check depends on external board availability.

## API and operation

`POST /api/search` accepts a JSON search specification and streams newline-delimited JSON. `GET /api/status` reports index coverage, refresh outcomes and enabled live providers. `POST /api/plan` extracts structured intent when configured. Interactive API docs are at `/docs`.

Use a single Uvicorn worker with a persistent `data/` directory. This portfolio implementation targets a curated employer index. The vector retriever currently scans the in-memory embedding matrix. At larger scale, measure throughput and memory before adding an approximate nearest-neighbour index. This repository ships runnable source and CI, with no always-on hosted service.

[Greenhouse documentation](https://docs.greenhouse.io/job-board.html) � [Lever documentation](https://github.com/lever/postings-api) � [Ashby documentation](https://developers.ashbyhq.com/docs/public-job-posting-api) � [Adzuna documentation](https://developer.adzuna.com/docs/search) � [Brave documentation](https://api-dashboard.search.brave.com/api-reference/web/search/get)
