import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class RequestLimits:
    total: int = 25
    elsewhere: int = 0
    reserve: int = 8
    per_run: int = 5
    interview: bool = False

    @property
    def capacity(self):
        return max(0, self.total - self.elsewhere - (0 if self.interview else self.reserve))


class RequestLedger:
    def __init__(self, path, application_id, limits, cache_seconds=0):
        self.path = path
        self.account = hashlib.sha256(application_id.strip().encode()).hexdigest()
        self.limits = limits
        self.cache_seconds = cache_seconds
        with self.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS adzuna_requests (
                    id INTEGER PRIMARY KEY, account TEXT NOT NULL, run_id TEXT NOT NULL,
                    query_key TEXT NOT NULL, started_at REAL NOT NULL, outcome TEXT
                );
                CREATE INDEX IF NOT EXISTS adzuna_by_account ON adzuna_requests(account, run_id, query_key);
                CREATE INDEX IF NOT EXISTS adzuna_by_query ON adzuna_requests(account, query_key, started_at);
                CREATE TABLE IF NOT EXISTS adzuna_cache (
                    account TEXT NOT NULL, query_key TEXT NOT NULL, received_at REAL NOT NULL, expires_at REAL NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY(account, query_key)
                );
            ''')
            db.execute('DELETE FROM adzuna_cache WHERE expires_at <= ? OR (account = ? AND ? = 0)',
                       (time.time(), self.account, self.cache_seconds))

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            yield db

    def claim(self, thread_id, query_key, *, retry=False):
        now = time.time()
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if self.cache_seconds:
                db.execute('DELETE FROM adzuna_cache WHERE expires_at <= ?', (now,))
                cached = db.execute('''SELECT payload, received_at FROM adzuna_cache
                                       WHERE account = ? AND query_key = ? AND received_at > ?''',
                                    (self.account, query_key, now - self.cache_seconds)).fetchone()
                if cached:
                    return None, None, (json.loads(cached[0]), cached[1])
            total, used = db.execute('''SELECT count(*), count(CASE WHEN run_id = ? THEN 1 END)
                                        FROM adzuna_requests WHERE account = ?''', (thread_id, self.account)).fetchone()
            if total >= self.limits.capacity or used >= self.limits.per_run:
                return None, 'budget_exhausted', None
            previous = db.execute('''SELECT outcome FROM adzuna_requests WHERE account = ? AND run_id = ? AND query_key = ?
                                     ORDER BY id''', (self.account, thread_id, query_key)).fetchall()
            if previous and (not retry or previous != [('transient',)]):
                return None, 'duplicate_query', None
            active = db.execute('''SELECT 1 FROM adzuna_requests WHERE account = ? AND query_key = ?
                                   AND (outcome IS NULL OR outcome = 'transient') AND started_at > ?
                                   AND run_id != ? LIMIT 1''', (self.account, query_key, now - 45, thread_id)).fetchone()
            if active:
                return None, 'query_in_progress', None
            cursor = db.execute('''INSERT INTO adzuna_requests (account, run_id, query_key, started_at)
                                   VALUES (?, ?, ?, ?)''', (self.account, thread_id, query_key, now))
            return cursor.lastrowid, None, None

    def finish(self, request_id, query_key, outcome, payload=None):
        now = time.time()
        with self.connection() as db:
            db.execute('UPDATE adzuna_requests SET outcome = ? WHERE id = ? AND account = ?', (outcome, request_id, self.account))
            if payload is not None and self.cache_seconds:
                db.execute('''INSERT INTO adzuna_cache VALUES (?, ?, ?, ?, ?) ON CONFLICT(account, query_key) DO UPDATE
                              SET received_at = excluded.received_at, expires_at = excluded.expires_at, payload = excluded.payload''',
                           (self.account, query_key, now, now + self.cache_seconds, json.dumps(payload)))

    def snapshot(self, thread_id=None):
        with self.connection() as db:
            total, used = db.execute('''SELECT count(*), count(CASE WHEN run_id = ? THEN 1 END) FROM adzuna_requests WHERE account = ?''',
                                     (thread_id, self.account)).fetchone()
        return {'local_requests_reserved': total, 'run_requests_reserved': used, 'run_limit': self.limits.per_run,
                'local_limit': self.limits.capacity, 'local_remaining': max(0, self.limits.capacity - total),
                'interview_reserve': 0 if self.limits.interview else self.limits.reserve}
