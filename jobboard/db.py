"""SQLite storage."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, company TEXT NOT NULL, company_key TEXT NOT NULL, title TEXT NOT NULL, title_key TEXT NOT NULL,
  url TEXT NOT NULL, locations TEXT NOT NULL DEFAULT '[]', countries TEXT NOT NULL DEFAULT '', remote INTEGER NOT NULL DEFAULT 0,
  categories TEXT NOT NULL DEFAULT '[]', terms TEXT NOT NULL DEFAULT '[]', term_past INTEGER NOT NULL DEFAULT 0,
  levels TEXT NOT NULL DEFAULT '[]', auth TEXT NOT NULL DEFAULT '', salary TEXT NOT NULL DEFAULT '', deadline TEXT,
  description TEXT NOT NULL DEFAULT '', skills TEXT NOT NULL DEFAULT '[]', category_hint TEXT NOT NULL DEFAULT '',
  given TEXT NOT NULL DEFAULT '{}', posted_at INTEGER, first_seen INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1,
  detail_tried INTEGER, score INTEGER NOT NULL DEFAULT 0, match TEXT NOT NULL DEFAULT '{}', hidden INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS jobs_fuzzy ON jobs(company_key, title_key);
CREATE INDEX IF NOT EXISTS jobs_active ON jobs(active, hidden, score);
CREATE TABLE IF NOT EXISTS job_sources(
  source TEXT NOT NULL, ref TEXT NOT NULL, job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, canon TEXT NOT NULL,
  url TEXT NOT NULL, direct INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1, misses INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(source, ref));
CREATE INDEX IF NOT EXISTS js_job ON job_sources(job_id);
CREATE INDEX IF NOT EXISTS js_canon ON job_sources(canon);
CREATE TABLE IF NOT EXISTS companies(
  key TEXT PRIMARY KEY, name TEXT NOT NULL, size TEXT NOT NULL DEFAULT '', team_size INTEGER, website TEXT NOT NULL DEFAULT '',
  about TEXT NOT NULL DEFAULT '', yc_batch TEXT NOT NULL DEFAULT '', yc_url TEXT NOT NULL DEFAULT '', location TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]',
  careers_url TEXT NOT NULL DEFAULT '', watch INTEGER NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0, hiring INTEGER NOT NULL DEFAULT 0,
  funded_at INTEGER, funding TEXT NOT NULL DEFAULT '', funding_url TEXT NOT NULL DEFAULT '', probed_at INTEGER);
CREATE TABLE IF NOT EXISTS boards(
  kind TEXT NOT NULL, slug TEXT NOT NULL, company TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '', polled_at INTEGER,
  etag TEXT NOT NULL DEFAULT '', fails INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', found INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(kind, slug));
CREATE TABLE IF NOT EXISTS source_status(name TEXT PRIMARY KEY, ran_at INTEGER, ok INTEGER, count INTEGER, message TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS applications(
  job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE, status TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
  applied_on TEXT, follow_up TEXT, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS app_events(id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, at INTEGER NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, kind TEXT NOT NULL, filename TEXT NOT NULL,
  created_at INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0, content TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS resumes(id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL DEFAULT '',
  content TEXT NOT NULL, text TEXT NOT NULL, skills TEXT NOT NULL DEFAULT '[]', updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lib_sections(id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL DEFAULT '{}', deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS lib_items(id INTEGER PRIMARY KEY, section_id INTEGER NOT NULL REFERENCES lib_sections(id) ON DELETE CASCADE, data TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS built_resumes(id INTEGER PRIMARY KEY, name TEXT NOT NULL, layout TEXT NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ai_usage(id INTEGER PRIMARY KEY, at INTEGER NOT NULL, task TEXT NOT NULL, model TEXT NOT NULL, input INTEGER, output INTEGER, cost REAL);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts USING fts5(title, company, locations, description, content='jobs', content_rowid='id', tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS jobs_ai AFTER INSERT ON jobs BEGIN
  INSERT INTO jobs_fts(rowid,title,company,locations,description) VALUES(new.id,new.title,new.company,new.locations,new.description); END;
CREATE TRIGGER IF NOT EXISTS jobs_ad AFTER DELETE ON jobs BEGIN
  INSERT INTO jobs_fts(jobs_fts,rowid,title,company,locations,description) VALUES('delete',old.id,old.title,old.company,old.locations,old.description); END;
CREATE TRIGGER IF NOT EXISTS jobs_au AFTER UPDATE OF title,company,locations,description ON jobs BEGIN
  INSERT INTO jobs_fts(jobs_fts,rowid,title,company,locations,description) VALUES('delete',old.id,old.title,old.company,old.locations,old.description);
  INSERT INTO jobs_fts(rowid,title,company,locations,description) VALUES(new.id,new.title,new.company,new.locations,new.description); END;
"""


def init() -> None:
    config.ensure_dirs()
    with connect() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        have = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
        for name, kind in (("closed_at", "INTEGER"), ("link_checked", "INTEGER"), ("link_dead", "INTEGER NOT NULL DEFAULT 0")):
            if name not in have:
                c.execute(f"ALTER TABLE jobs ADD COLUMN {name} {kind}")


@contextmanager
def connect():
    c = sqlite3.connect(config.DATA / "jobs.db", timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        with c:
            yield c
    finally:
        c.close()


def now() -> int:
    return int(time.time())


def get_kv(c, key: str, default=None):
    r = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else default


def set_kv(c, key: str, value) -> None:
    c.execute("INSERT INTO kv VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))


DEFAULT_PROFILE = {
    "first_name": "", "last_name": "", "categories": [], "terms": [], "countries": [], "cities": [], "level": "undergrad",
    "authorized": [], "us_person": False, "answers": [], "setup_done": False, "ai_funding": False,
}


def profile(c) -> dict:
    return DEFAULT_PROFILE | (get_kv(c, "profile") or {})
