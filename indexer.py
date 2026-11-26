import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from threading import Lock

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

from domain import eligible, details, merge, words

STOP = set("i a an the to in for of and or with jobs job roles role want looking find that me my as".split())
ALIASES = {"ml":["machine","learning"],"rag":["retrieval","augmented"],"backend":["api","server"],
           "nlp":["language"],"js":["javascript"],"sde":["software","engineer"],"fresher":["graduate","junior"]}


class Index:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.embedding = None
        self.lock = Lock()
        with closing(self.connect()) as db, db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS jobs (bucket TEXT, id TEXT, payload TEXT, seen REAL, PRIMARY KEY(bucket,id));
            CREATE INDEX IF NOT EXISTS jobs_seen ON jobs(seen);
            CREATE VIRTUAL TABLE IF NOT EXISTS lookup USING fts5(title,company,location,description);
            CREATE TABLE IF NOT EXISTS refreshes(bucket TEXT PRIMARY KEY, at REAL, status TEXT, count INTEGER);
            """)
        self.expire()

    def connect(self):
        return sqlite3.connect(self.path,timeout=30)

    def expire(self):
        with closing(self.connect()) as db, db:
            cutoff = time.time()-72*3600
            db.execute("DELETE FROM lookup WHERE rowid IN (SELECT rowid FROM jobs WHERE seen<?)",(cutoff,))
            db.execute("DELETE FROM jobs WHERE seen<?",(cutoff,))

    def replace(self,bucket,items):
        items = {x["id"]:x for x in items if x}
        now = time.time()
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM lookup WHERE rowid IN (SELECT rowid FROM jobs WHERE bucket=?)",(bucket,))
            db.execute("DELETE FROM jobs WHERE bucket=?",(bucket,))
            for item in items.values():
                row = db.execute("INSERT INTO jobs VALUES(?,?,?,?)",(bucket,item["id"],json.dumps(item),now))
                db.execute("INSERT INTO lookup(rowid,title,company,location,description) VALUES(?,?,?,?,?)",
                           (row.lastrowid,item["title"],item["company"],item["location"],item["description"]))
            db.execute("INSERT OR REPLACE INTO refreshes VALUES(?,?,?,?)",(bucket,now,"ok",len(items)))

    def failed(self,bucket,reason):
        with closing(self.connect()) as db, db:
            n=db.execute("SELECT COUNT(*) FROM jobs WHERE bucket=?",(bucket,)).fetchone()[0]
            db.execute("INSERT OR REPLACE INTO refreshes VALUES(?,?,?,?)",(bucket,time.time(),reason,n))

    def status(self):
        with closing(self.connect()) as db:
            db.row_factory=sqlite3.Row
            n=db.execute("SELECT COUNT(DISTINCT id) FROM jobs").fetchone()[0]
            return n,[dict(r) for r in db.execute("SELECT * FROM refreshes ORDER BY bucket")]

    def rebuild_vectors(self):
        with closing(self.connect()) as db:
            items=[json.loads(p) for p, in db.execute("SELECT payload FROM jobs ORDER BY id")]
        if len(items)<3:
            with self.lock:
                self.embedding=None
            return
        texts=[j["title"]+" "+j["title"]+" "+j["description"][:2200] for j in items]
        tf=TfidfVectorizer(stop_words="english",max_features=14000)
        sparse=tf.fit_transform(texts)
        if min(sparse.shape)<3:
            return
        svd=TruncatedSVD(n_components=min(64,min(sparse.shape)-1),random_state=42,n_iter=3)
        matrix=normalize(svd.fit_transform(sparse)).astype("float32")
        with self.lock:
            self.embedding=tf,svd,matrix,items

    def search(self,s):
        original=[w for w in words(s.q) if w not in STOP][:25]
        terms=list(dict.fromkeys(original+[a for t in original for a in ALIASES.get(t,[])]))
        with closing(self.connect()) as db:
            if terms:
                expr=" OR ".join('"'+t+'"' for t in terms)
                sql="""SELECT j.payload FROM lookup JOIN jobs j ON j.rowid=lookup.rowid
                       WHERE lookup MATCH ? ORDER BY bm25(lookup,6,2,1,1)"""
                rows=db.execute(sql,(expr,))
            else:
                rows=db.execute("SELECT payload FROM jobs ORDER BY seen DESC,id")
            matches=[]
            for (payload,) in rows:
                row=json.loads(payload)
                if eligible(row,s):
                    matches.append(row)
                if len(matches)>=240:
                    break
        with self.lock:
            vector=self.embedding
        semantic=[]
        if original and vector:
            tf,svd,matrix,items=vector
            qv=normalize(svd.transform(tf.transform([" ".join(terms)])))[0]
            similarities=matrix@qv
            for idx in np.argsort(-similarities):
                if similarities[idx]<.19 or len(semantic)>=120:
                    break
                if eligible(items[idx],s):
                    semantic.append(items[idx])
        # Reciprocal rank fusion. Only IDs still present in the authoritative index can reappear.
        if semantic:
            with closing(self.connect()) as db:
                ids=[j["id"] for j in semantic]
                slots=",".join("?" for _ in ids)
                current={i:json.loads(p) for i,p in db.execute(f"SELECT id,payload FROM jobs WHERE id IN ({slots})",ids)}
            semantic=[current[i] for i in ids if i in current and eligible(current[i],s)]
        return rank_lists([matches,semantic],s)


def rank_lists(lists,s):
    scores,items={},{}
    for listing in lists:
        seen=set()
        for rank,j in enumerate(listing,1):
            key=j["id"]
            if key in seen:
                continue
            seen.add(key)
            items[key]=j
            scores[key]=scores.get(key,0)+1/(50+rank)
    out=[]
    terms=list(dict.fromkeys(t for t in words(s.q) if t not in STOP))
    for key,j in items.items():
        tokens=set(words(j["title"]+" "+j["description"]))
        hit=[t for t in terms if t in tokens]
        skills=[t for t in words(s.skills) if t in tokens]
        level,years=details(j)
        row=dict(j,score=round(scores[key]+min(.009,.002*len(set(skills)))+.002*len(hit)/max(1,len(terms)),6),
                 level=level,years=sorted(years),matches=hit,skills=skills)
        sentences=j["description"].split(". ")
        row["evidence"]=max(sentences,key=lambda x:sum(t in x.lower() for t in hit+skills),default="")[:350]
        out.append(row)
    return merge(out,s)
