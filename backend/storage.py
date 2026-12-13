import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from .models import Preferences


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def model_retry_for(run):
    if run['status'] == 'partial' and run['retrieved'] > run['assessed']:
        if (pending := run['pending']) and pending.get('kind') == 'model_retry':
            return pending if pending.get('node') == 'reassess' and 0 <= pending.get('count', 2) < 2 else None
        return {'kind': 'model_retry', 'node': 'reassess', 'count': 0, 'available_at': None}
    if run['status'] != 'failed' or run['attempts'] or run['retrieved'] or run['assessed']:
        return None
    if (pending := run['pending']) and pending.get('kind') == 'model_retry':
        return pending if pending.get('node') in ('assess', 'draft_plan') and 0 <= pending.get('count', 2) < 2 else None
    for message, node in (('Search planning failed.', 'draft_plan'), ('Request assessment failed.', 'assess')):
        if run['error'] and run['error'].startswith(message):
            return {'kind': 'model_retry', 'node': node, 'count': 0, 'available_at': None}
    return None


class RunStore:
    def __init__(self, path):
        self.path = path
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript('''
                CREATE TABLE IF NOT EXISTS preferences (owner TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, request TEXT NOT NULL, preferences TEXT NOT NULL,
                    status TEXT NOT NULL, stage TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    pending TEXT, resume TEXT, report TEXT, error TEXT, events TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0, retrieved INTEGER NOT NULL DEFAULT 0, assessed INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS runs_by_owner ON runs(owner, created_at DESC);
            ''')
        self.preference_connection = None
        self.preference_store = None
        try:
            from langgraph.store.sqlite import SqliteStore
        except (ImportError, OSError):
            # Keep setup and local preferences available before graph dependencies are installed.
            return
        self.preference_connection = sqlite3.connect(self.path, timeout=10, check_same_thread=False, isolation_level=None)
        self.preference_store = SqliteStore(self.preference_connection)
        self.preference_store.setup()

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def preferences(self, owner):
        if self.preference_store is not None:
            item = self.preference_store.get(('talentmetric', owner), 'preferences')
            if item is not None:
                return Preferences.model_validate(item.value)
        with self.connection() as db:
            row = db.execute('SELECT value FROM preferences WHERE owner = ?', (owner,)).fetchone()
        return Preferences.model_validate_json(row['value']) if row else Preferences()

    def save_preferences(self, owner, preferences):
        if self.preference_store is not None:
            self.preference_store.put(('talentmetric', owner), 'preferences', preferences.model_dump())
            return
        with self.connection() as db:
            db.execute('INSERT INTO preferences VALUES (?, ?) ON CONFLICT(owner) DO UPDATE SET value = excluded.value',
                       (owner, preferences.model_dump_json()))

    def create(self, owner, request, preferences):
        identity, now = str(uuid4()), timestamp()
        request_json, preferences_json = request.model_dump_json(), preferences.model_dump_json()
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('''SELECT id FROM runs WHERE owner = ? AND request = ? AND preferences = ?
                                     AND status IN ('queued', 'running', 'waiting') ORDER BY created_at DESC LIMIT 1''',
                                  (owner, request_json, preferences_json)).fetchone()
            if existing:
                return existing['id']
            active = db.execute("SELECT count(*) FROM runs WHERE status IN ('queued', 'running')").fetchone()[0]
            if active >= 12:
                return None
            db.execute('''INSERT INTO runs (id, owner, request, preferences, status, stage, created_at, updated_at, events)
                          VALUES (?, ?, ?, ?, 'queued', 'queued', ?, ?, ?)''',
                       (identity, owner, request_json, preferences_json, now, now,
                        json.dumps([{'stage': 'queued', 'at': now}])))
        return identity

    def get(self, identity, owner=None):
        with self.connection() as db:
            if owner is None:
                row = db.execute('SELECT * FROM runs WHERE id = ?', (identity,)).fetchone()
            else:
                row = db.execute('SELECT * FROM runs WHERE id = ? AND owner = ?', (identity, owner)).fetchone()
        if not row:
            return None
        result = dict(row)
        for name in ('request', 'preferences', 'pending', 'resume', 'report', 'events'):
            result[name] = json.loads(result[name]) if result[name] is not None else None
        return result

    def history(self, owner):
        with self.connection() as db:
            rows = db.execute('''SELECT id, request, status, stage, created_at, updated_at, retrieved, assessed
                                 FROM runs WHERE owner = ? ORDER BY created_at DESC LIMIT 100''', (owner,)).fetchall()
        return [dict(row) | {'request': json.loads(row['request'])} for row in rows]

    def claim(self, identity):
        with self.connection() as db:
            changed = db.execute("UPDATE runs SET status = 'running', updated_at = ? WHERE id = ? AND status = 'queued'",
                                 (timestamp(), identity)).rowcount
        return self.get(identity) if changed else None

    def queue_resume(self, identity, owner, response):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT pending, status FROM runs WHERE id = ? AND owner = ?', (identity, owner)).fetchone()
            if not row or row['status'] != 'waiting' or json.loads(row['pending'])['id'] != response.interrupt_id:
                return False
            active = db.execute("SELECT count(*) FROM runs WHERE status IN ('queued', 'running')").fetchone()[0]
            if active >= 12:
                return None
            db.execute("UPDATE runs SET status = 'queued', stage = 'resuming', updated_at = ?, resume = ? WHERE id = ?",
                       (timestamp(), response.model_dump_json(), identity))
        return True

    def queue_model_retry(self, identity, owner):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT status, attempts, retrieved, assessed, pending, error FROM runs WHERE id = ? AND owner = ?',
                             (identity, owner)).fetchone()
            if not row:
                return 'unavailable'
            run = dict(row)
            run['pending'] = json.loads(row['pending']) if row['pending'] else None
            retry = model_retry_for(run)
            if retry is None:
                return 'unavailable'
            if retry['available_at'] and datetime.fromisoformat(retry['available_at']) > datetime.now(timezone.utc):
                return 'cooldown'
            active = db.execute("SELECT count(*) FROM runs WHERE status IN ('queued', 'running')").fetchone()[0]
            if active >= 12:
                return 'busy'
            resume = json.dumps({'retry_node': retry['node'], 'retry_count': retry['count'] + 1})
            db.execute("UPDATE runs SET status = 'queued', stage = 'resuming', updated_at = ?, resume = ? WHERE id = ?",
                       (timestamp(), resume, identity))
        return 'queued'

    def progress(self, identity, stage, *, attempts, retrieved, assessed):
        now = timestamp()
        with self.connection() as db:
            row = db.execute('SELECT stage, events FROM runs WHERE id = ?', (identity,)).fetchone()
            events = json.loads(row['events'])
            if stage != row['stage']:
                events.append({'stage': stage, 'at': now, 'status': 'running', 'attempts': attempts,
                               'retrieved': retrieved, 'assessed': assessed})
            elif stage == 'resuming' and (not events or events[-1]['stage'] != stage):
                events.append({'stage': stage, 'at': now, 'status': 'running'})
            db.execute('''UPDATE runs SET stage = ?, updated_at = ?, attempts = ?, retrieved = ?, assessed = ?, events = ?
                          WHERE id = ?''', (stage, now, attempts, retrieved, assessed, json.dumps(events[-60:]), identity))

    def finish(self, identity, status, *, pending=None, report=None, error=None):
        stage, now = pending['kind'] if status == 'waiting' and pending else status, timestamp()
        with self.connection() as db:
            events = json.loads(db.execute('SELECT events FROM runs WHERE id = ?', (identity,)).fetchone()['events'])
            events.append({'stage': stage, 'at': now, 'status': status})
            db.execute('''UPDATE runs SET status = ?, stage = ?, updated_at = ?, pending = ?, report = ?, error = ?,
                          resume = NULL, events = ? WHERE id = ?''',
                       (status, stage, now, json.dumps(pending) if pending else None, json.dumps(report) if report else None,
                        error, json.dumps(events[-60:]), identity))

    def interrupted_runs(self):
        with self.connection() as db:
            db.execute("UPDATE runs SET status = 'queued' WHERE status = 'running'")
            return [row['id'] for row in db.execute("SELECT id FROM runs WHERE status = 'queued'")]

    def close(self):
        if self.preference_connection is not None:
            self.preference_connection.close()
