"""Shared harness: one uvicorn subprocess per test class, one throwaway database each.

The app creates its database at import time, so every database needs its own
process. The harness refuses to run against any path that is not inside the
system temp directory, which keeps data/pantry.db and the Docker volume safe.
"""
import json
import os
import re
from contextlib import contextmanager
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PASSWORD = 'test'
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


_test_dirs = set()


@contextmanager
def disposable_directory():
    with tempfile.TemporaryDirectory(prefix='pantry-test-') as tmp:
        root = Path(tmp).resolve()
        _test_dirs.add(root)
        try:
            yield root
        finally:
            _test_dirs.remove(root)


def assert_disposable(db_path):
    path = Path(db_path).resolve()
    if path.parent not in _test_dirs or REPO in path.parents:
        raise RuntimeError(f'Refusing to use {path}: expected a database in a live test directory')


class Response:
    def __init__(self, status, headers, raw):
        self.status, self.headers, self.raw = status, headers, raw

    @property
    def json(self):
        return json.loads(self.raw)


class AppServer:
    """Runs `uvicorn app:app` against db_path and stops it again."""

    def __init__(self, db_path, password=PASSWORD, env=None):
        assert_disposable(db_path)
        self.db_path, self.password, self.extra_env = str(Path(db_path).resolve()), password, env or {}
        self.proc = None
        self.port = None
        self.log = Path(self.db_path).with_suffix('.log')

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}'

    def start(self):
        assert_disposable(self.db_path)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(('PANTRY_', 'UVICORN_')) and k != 'WEB_CONCURRENCY'}
        env.update(PANTRY_DB=self.db_path, PANTRY_PASSWORD=self.password, PYTHONDONTWRITEBYTECODE='1', **self.extra_env)
        # Let the OS allocate the port at bind time so concurrent runs cannot race.
        self.port = None
        with open(self.log, 'wb') as log:
            self.proc = subprocess.Popen(
                [sys.executable, '-m', 'uvicorn', 'app:app', '--host', '127.0.0.1', '--port', '0',
                 '--no-use-colors', '--log-level', 'info'],
                cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f'Server exited early:\n{self.log.read_text()}')
            if self.port is None:
                match = re.search(r'Uvicorn running on http://127[.]0[.]0[.]1:(\d+)', self.log.read_text())
                if not match:
                    time.sleep(0.05)
                    continue
                self.port = int(match[1])
            try:
                self.request('GET', '/api/state')
                return self
            except OSError:
                time.sleep(0.05)
        self.stop()
        raise RuntimeError(f'Server not ready in 20 seconds:\n{self.log.read_text()}')

    def stop(self):
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def request(self, method, path, body=None, token=None):
        data, headers = None, {}
        if body is not None:
            data, headers['Content-Type'] = json.dumps(body).encode(), 'application/json'
        if token:
            headers['Cookie'] = f'pantry_session={token}'
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with _opener.open(req, timeout=10) as r:
                return Response(r.status, r.headers, r.read())
        except urllib.error.HTTPError as e:
            return Response(e.code, e.headers, e.read())

    def login(self, password=None):
        r = self.request('POST', '/api/login', {'password': self.password if password is None else password})
        return r, token_from(r)


def token_from(response):
    for header in response.headers.get_all('Set-Cookie') or []:
        if header.startswith('pantry_session='):
            return header.split(';')[0].split('=', 1)[1]
    return None


def sql(db_path, query, params=()):
    assert_disposable(db_path)
    c = sqlite3.connect(db_path)
    try:
        with c:
            return c.execute(query, params).fetchall()
    finally:
        c.close()


class ServerCase(unittest.TestCase):
    """Starts a server once per class. Before each test the data tables are
    reset to a fresh install (3 seeded stores, everything else empty), unless
    RESET is False. Logged-in sessions are kept."""
    RESET = True
    PASSWORD = PASSWORD
    ENV = {}  # extra environment variables for the server process

    @classmethod
    def setUpClass(cls):
        cls.tmp = cls.enterClassContext(disposable_directory())
        cls.db_path = str(cls.tmp / 'test.db')
        cls.server = AppServer(cls.db_path, cls.PASSWORD, cls.ENV)
        cls.addClassCleanup(cls.server.stop)
        cls.server.start()
        _, cls.token = cls.server.login()
        cls.seed_stores = sql(cls.db_path, 'SELECT * FROM stores ORDER BY id')

    def setUp(self):
        if self.RESET:
            for table in ('catalog_store_sizes', 'meal_plans', 'recipes', 'groceries', 'history', 'catalog', 'stores'):
                self.sql(f'DELETE FROM {table}')
            for row in self.seed_stores:
                self.sql('INSERT INTO stores VALUES(?,?,?,?,?)', row)

    def sql(self, query, params=()):
        return sql(self.db_path, query, params)

    def api(self, method, path, body=None, token=True):
        return self.server.request(method, path, body, self.token if token is True else token)

    def state(self):
        return self.api('GET', '/api/state').json

    def add_item(self, name='Milk', quantity=1, package_size=1, unit='item', **extra):
        """POST /api/items and return the new groceries row id."""
        r = self.api('POST', '/api/items', dict(name=name, quantity=quantity, package_size=package_size,
                                                unit=unit, **extra))
        self.assertEqual(r.status, 200, r.raw)
        return self.sql('SELECT max(id) FROM groceries')[0][0]

    def catalog_id(self, name):
        return self.sql('SELECT id FROM catalog WHERE name=?', (name,))[0][0]
