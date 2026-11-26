"""Read the first five public listing pages on the Python Software Foundation job board."""
from pathlib import Path
import scrapy


class PythonJobs(scrapy.Spider):
    name="pythonjobs"
    allowed_domains=["python.org"]
    start_urls=["https://www.python.org/jobs/"]
    custom_settings={"ROBOTSTXT_OBEY":True,"USER_AGENT":"RoleAtlas/1.0 (+https://github.com/addie9999/roleatlas-job-search)",
                     "CONCURRENT_REQUESTS_PER_DOMAIN":1,"DOWNLOAD_DELAY":1.5,"AUTOTHROTTLE_ENABLED":True,
                     "DOWNLOAD_TIMEOUT":12,"RETRY_TIMES":1}

    def parse(self,response):
        cards=response.css(".list-recent-jobs li")
        if not cards:
            return
        for card in cards:
            title=card.css(".listing-company-name a::text").get()
            link=card.css(".listing-company-name a::attr(href)").get()
            if not title or not link:
                continue
            company=" ".join(x.strip() for x in card.css(".listing-company-name::text").getall() if x.strip())
            yield dict(title=title,company=company,location=" ".join(card.css(".listing-location a::text").getall()),
                       description=" ".join(card.css(".listing-job-type a::text").getall()),
                       url=response.urljoin(link),posted=card.css("time::attr(datetime)").get(""),source="Python.org")
        page=response.meta.get("page",1)
        next_link=response.css("a[rel=next]::attr(href),li.next a::attr(href)").get()
        if next_link and page<5:
            yield response.follow(next_link,callback=self.parse,meta={"page":page+1})
        else:
            Path(self.marker).touch()
