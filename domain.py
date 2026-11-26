import hashlib
import re
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field


class Search(BaseModel):
    q: str = Field(default="", max_length=300)
    location: str = Field(default="", max_length=100)
    entry: bool = False
    remote: bool = False
    year: str = Field(default="", pattern=r"^(20\d{2})?$")
    strict_year: bool = False
    skills: str = Field(default="", max_length=200)
    hidden: list[str] = Field(default_factory=list, max_length=500)
    limit: int = Field(default=60, ge=1, le=200)


def plain(value):
    value = unescape(str(value or ""))
    if "<" in value:
        value = BeautifulSoup(value, "html.parser").get_text(" ", strip=True)
    return " ".join(value.split())


def canonical(url):
    parts = urlsplit(str(url or ""))
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
        return ""
    pairs = [(k,v) for k,v in parse_qsl(parts.query) if not k.lower().startswith("utm_")
             and k.lower() not in {"gh_src","lever-source","source","ref"}]
    return urlunsplit((parts.scheme.lower(),parts.netloc.lower(),parts.path.rstrip("/"),urlencode(sorted(pairs)),""))


def job(title, company, location, description, url, source, posted="", kind="job"):
    url = canonical(url)
    title = plain(title)
    if not url or not title:
        return None
    return dict(id=hashlib.sha256(url.encode()).hexdigest()[:24], title=title[:300], company=plain(company)[:140],
                location=plain(location)[:400], description=plain(description)[:14000], url=url, source=source,
                posted=str(posted or "")[:10], kind=kind)


def words(s):
    return re.findall(r"[a-z0-9]+", s.casefold())


def locations(s):
    return s.lower().replace("bangalore","bengaluru").replace("gurgaon","gurugram")


def details(j):
    title, desc = j["title"].lower(), j["description"].lower()
    senior = re.search(r"\b(senior|sr|staff|principal|lead|manager|director|head)\b",title)
    early = re.search(r"\b(junior|jr|graduate|intern(?:ship)?|entry.level|fresher|apprentice)\b",title)
    early = early or re.search(r"\b(?:0\s*[-–]\s*[12] years|new graduates?|fresh graduates?|no experience required)\b",desc)
    yrs = set(re.findall(r"(?:class of|batch of|graduating in|graduates? of)\s*(20\d{2})",desc))
    yrs.update(re.findall(r"\b(20\d{2})\s+(?:graduates?|batch)\b",desc))
    return ("Senior" if senior else "Early career" if early else "Unspecified"), yrs


def eligible(j, s):
    level, years = details(j)
    cities = [c.strip() for c in re.split(r",|\bor\b", locations(s.location)) if c.strip()]
    if cities and not any(c in locations(j["location"]) for c in cities):
        return False
    if s.entry and level != "Early career":
        return False
    if s.remote and not re.search(r"\bremote\b",j["location"]+" "+j["title"],re.I):
        return False
    return not (s.year and ((years and s.year not in years) or (s.strict_year and not years)))


def merge(ranked, s):
    by_id, output = {}, []
    for item in sorted(ranked, key=lambda j:(-j["score"],j["title"],j["id"])):
        if item["id"] in s.hidden or not eligible(item,s):
            continue
        # Canonical URL is reliable across providers. Distinct requisitions retain separate seats.
        key = item["id"]
        if key in by_id:
            sources = by_id[key]["sources"]
            if item["source"] not in sources:
                sources.append(item["source"])
            continue
        row = dict(item,sources=[item["source"]])
        by_id[key] = row
        output.append(row)
    return output[:s.limit]
