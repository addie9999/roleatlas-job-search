"""Small, labelled retrieval regression set; latency excludes network and indexing."""
import math
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

from domain import Search, job
from indexer import Index


def main():
    samples=[
       ("Graduate Python Backend Engineer","Bengaluru","Python API SQL. Class of 2027."),
       ("Junior API Developer","Pune","Python backend, REST and PostgreSQL."),
       ("Senior Backend Engineer","Pune","Python backend architecture."),
       ("Machine Learning Intern","Bengaluru","NLP, retrieval augmented generation, Python."),
       ("Robotics Graduate Engineer","Pune","ROS robotics and sensor fusion."),
       ("Product Designer","London","Design systems and usability."),
       ("Data Analyst Intern","Pune","SQL dashboards and analytics."),
       ("Customer Support Associate","Remote India","Customer success and service."),
    ]
    rows=[job(t,"Fixture",l,d,f"https://example.org/role/{i}","Fixture") for i,(t,l,d) in enumerate(samples)]
    cases=[(Search(q="python backend",entry=True),{0:3,1:3}), (Search(q="nlp retrieval",entry=True),{3:3}),
           (Search(q="robotics",entry=True,location="Pune"),{4:3}), (Search(q="SQL analytics",location="Pune",entry=True),{6:3,1:1})]
    with tempfile.TemporaryDirectory() as d:
        idx=Index(Path(d)/"eval.db")
        idx.replace("fixture",rows)
        idx.rebuild_vectors()
        for mode in ("hybrid","keyword"):
            if mode=="keyword":
                idx.embedding=None
            scores,times=[],[]
            for s,labels in cases:
                for _ in range(10):
                    start=perf_counter()
                    hits=idx.search(s)
                    times.append(1000*(perf_counter()-start))
                gain=lambda rel,rank:(2**rel-1)/math.log2(rank+2)
                actual=sum(gain(labels.get(int(j["url"].rsplit("/",1)[1]),0),i) for i,j in enumerate(hits[:5]))
                ideal=sum(gain(g,i) for i,g in enumerate(sorted(labels.values(),reverse=True)[:5]))
                scores.append(actual/ideal)
            print(f"{mode}: nDCG@5={sum(scores)/len(scores):.3f}, median={median(times):.1f}ms, "
                  f"p95={sorted(times)[math.ceil(.95*len(times))-1]:.1f}ms (8 fixture jobs, 4 queries)")
if __name__=="__main__":
    main()
