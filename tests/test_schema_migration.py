import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from support import AppServer, REPO, assert_disposable, disposable_directory, sql

TABLES = ['stores', 'catalog', 'groceries', 'history', 'sessions', 'recipes', 'meal_plans', 'catalog_store_sizes']

# Expected schema: (column, NOT NULL) in order, unique column sets, and foreign keys
# as (column, table, referenced column, on delete).
EXPECTED = {
    'stores': dict(primary=('id',), columns=[('id', False), ('name', True), ('cadence', True), ('next_trip', True),
                            ('aisles', True)],
                   unique={('name',)}, fks=set()),
    'catalog': dict(primary=('id',), columns=[('id', False), ('name', True), ('category', True), ('store_id', False),
                             ('package_size', True), ('unit', True)],
                    unique={('name',)}, fks={('store_id', 'stores', 'id', 'NO ACTION')}),
    'groceries': dict(primary=('id',), columns=[('id', False), ('item_id', True), ('store_id', False), ('quantity', True),
                               ('done', False), ('package_size', True), ('unit', True)],
                      unique=set(), fks={('item_id', 'catalog', 'id', 'NO ACTION'),
                                         ('store_id', 'stores', 'id', 'NO ACTION')}),
    'history': dict(primary=('id',), columns=[('id', False), ('item_id', False), ('store_id', False), ('quantity', False),
                             ('package_size', False), ('unit', False), ('purchased_at', False)],
                    unique=set(), fks={('item_id', 'catalog', 'id', 'NO ACTION'),
                                       ('store_id', 'stores', 'id', 'NO ACTION')}),
    'sessions': dict(primary=('token',), columns=[('token', False)], unique={('token',)}, fks=set()),
    'recipes': dict(primary=('id',), columns=[('id', False), ('name', True), ('servings', True), ('instructions', True),
                             ('source_url', False), ('ingredients', True)],
                    unique=set(), fks=set()),
    'catalog_store_sizes': dict(primary=('item_id', 'store_id'),
                                columns=[('item_id', True), ('store_id', True), ('package_size', True)],
                                unique={('item_id', 'store_id')},
                                fks={('item_id', 'catalog', 'id', 'CASCADE'), ('store_id', 'stores', 'id', 'CASCADE')}),
    'meal_plans': dict(primary=('day', 'slot'), columns=[('day', True), ('slot', True), ('recipe_id', True), ('servings', True)],
                       unique={('day', 'slot')}, fks={('recipe_id', 'recipes', 'id', 'CASCADE')}),
}

# The five tables the app created before recipes and meal plans existed (copied from app.py v0.1).
OLD_SCHEMA = '''
CREATE TABLE stores(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,cadence INTEGER NOT NULL,next_trip TEXT NOT NULL,aisles TEXT NOT NULL);
CREATE TABLE catalog(id INTEGER PRIMARY KEY,name TEXT COLLATE NOCASE UNIQUE NOT NULL,category TEXT NOT NULL,store_id INTEGER REFERENCES stores(id),package_size REAL NOT NULL DEFAULT 1,unit TEXT NOT NULL DEFAULT 'item');
CREATE TABLE groceries(id INTEGER PRIMARY KEY,item_id INTEGER NOT NULL REFERENCES catalog(id),store_id INTEGER REFERENCES stores(id),quantity REAL NOT NULL,done INTEGER DEFAULT 0,package_size REAL NOT NULL,unit TEXT NOT NULL);
CREATE TABLE history(id INTEGER PRIMARY KEY,item_id INTEGER REFERENCES catalog(id),store_id INTEGER REFERENCES stores(id),quantity REAL,package_size REAL,unit TEXT,purchased_at TEXT);
CREATE TABLE sessions(token TEXT PRIMARY KEY);
'''
OLD_ROWS = '''
INSERT INTO stores VALUES(1,'Walmart',3,'2020-01-01','Produce,Other');
INSERT INTO stores VALUES(2,'Costco',30,'2020-02-02','Bulk,Café & “deli”');
INSERT INTO catalog VALUES(1,'Milk','Dairy & eggs',1,1.5,'L');
INSERT INTO catalog VALUES(2,'Rice','Pantry',NULL,5,'kg');
INSERT INTO groceries VALUES(1,1,1,2,0,1.5,'L');
INSERT INTO groceries VALUES(2,2,NULL,1,1,5,'kg');
INSERT INTO history VALUES(1,1,1,3,1.5,'L','2019-12-31');
INSERT INTO history VALUES(2,2,NULL,NULL,NULL,NULL,NULL);
INSERT INTO sessions VALUES('old-session-token');
'''
OLD_TABLES = ['stores', 'catalog', 'groceries', 'history', 'sessions']
SEEDS = ['Harris Teeter', 'Walmart', 'Sam’s Club']


def schema_of(path):
    assert_disposable(path)
    c = sqlite3.connect(path)
    try:
        tables = [r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        found = {}
        for t in tables:
            unique = set()
            for _, index, is_unique, *_ in c.execute(f'PRAGMA index_list({t})').fetchall():
                if is_unique:
                    unique.add(tuple(r[2] for r in c.execute(f'PRAGMA index_info({index})')))
            columns = c.execute(f'PRAGMA table_info({t})').fetchall()
            # SQLite does not create a separate index for INTEGER PRIMARY KEY.
            primary = sorted((r[5], r[1]) for r in columns if r[5])
            found[t] = dict(
                primary=tuple(name for _, name in primary),
                columns=[(r[1], bool(r[3])) for r in columns],
                unique=unique,
                fks={(r[3], r[2], r[4], r[6]) for r in c.execute(f'PRAGMA foreign_key_list({t})')})
        return found
    finally:
        c.close()


def dump(path, tables=TABLES):
    """Every row of every table, as stored (value and SQLite type)."""
    assert_disposable(path)
    c = sqlite3.connect(path)
    try:
        rows = {}
        for table in tables:
            columns = c.execute(f'PRAGMA table_info({table})')
            types = ', '.join(f'typeof({column[1]})' for column in columns)
            rows[table] = c.execute(f'SELECT *, {types} FROM {table} ORDER BY rowid').fetchall()
        return rows
    finally:
        c.close()


def ddl(path, tables):
    return sql(path, "SELECT name, sql FROM sqlite_master WHERE type='table' AND name IN (%s) ORDER BY name"
               % ','.join('?' * len(tables)), tables)


class TempDbCase(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(disposable_directory())
        self.db = str(self.tmp / 'test.db')

    def make_old_db(self):
        assert_disposable(self.db)
        c = sqlite3.connect(self.db)
        try:
            with c:
                c.executescript(OLD_SCHEMA + OLD_ROWS)
        finally:
            c.close()

    def run_app(self, check=None):
        """Start the app on self.db, call check(server) if given, stop it again."""
        server = AppServer(self.db)
        self.addCleanup(server.stop)
        server.start()
        try:
            if check:
                check(server)
        finally:
            server.stop()


class SchemaTests(TempDbCase):
    def test_server_refuses_a_database_inside_the_repository(self):
        with self.assertRaises(RuntimeError):
            AppServer(REPO / 'unsafe-test.db')


    def test_unrelated_temp_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as other:
            with self.assertRaises(RuntimeError):
                AppServer(Path(other) / 'test.db')

    def test_first_start_creates_exactly_the_expected_schema(self):
        self.run_app()
        found = schema_of(self.db)
        self.assertEqual(sorted(found), sorted(TABLES))
        for table in TABLES:
            with self.subTest(table=table):
                self.assertEqual(found[table], EXPECTED[table])

    def test_catalog_names_are_case_insensitive(self):
        self.run_app()
        [(catalog_sql,)] = sql(self.db, "SELECT sql FROM sqlite_master WHERE name='catalog'")
        self.assertIn('COLLATE NOCASE', catalog_sql)

    def test_first_start_seeds_only_the_three_stores(self):
        self.run_app()
        self.assertEqual([r[0] for r in sql(self.db, 'SELECT name FROM stores ORDER BY id')], SEEDS)
        for table in TABLES[1:]:
            self.assertEqual(sql(self.db, f'SELECT count(*) FROM {table}'), [(0,)], table)


class MigrationTests(TempDbCase):
    def test_old_database_keeps_every_row_and_gains_the_new_tables(self):
        self.make_old_db()
        before = dump(self.db, OLD_TABLES)
        old_ddl = ddl(self.db, OLD_TABLES)
        self.assertEqual(sorted(schema_of(self.db)), sorted(OLD_TABLES))

        def use_new_tables(server):
            _, token = server.login()
            rid = server.request('POST', '/api/recipes', dict(
                name='Rice bowl', servings=2, ingredients=[dict(name='Rice', quantity=1, unit='kg')]), token)
            self.assertEqual((rid.status, rid.json), (200, {'id': 1}))
            r = server.request('PUT', '/api/meal-plans/2030-01-07/dinner', dict(recipe_id=1, servings=4), token)
            self.assertEqual(r.status, 200)
            week = server.request('GET', '/api/meal-plans?start=2030-01-07', token=token).json
            self.assertEqual(week, [dict(day='2030-01-07', slot='dinner', recipe_id=1, servings=4)])
            # the old session still works
            self.assertEqual(server.request('GET', '/api/state', token='old-session-token').status, 200)
        self.run_app(use_new_tables)
        # Repeat startup with populated v0.2 tables, including the original session.
        upgraded = dump(self.db)
        self.run_app()
        self.assertEqual(dump(self.db), upgraded)
        self.assertEqual(sql(self.db, 'PRAGMA foreign_key_check'), [])
        self.assertEqual(sql(self.db, 'PRAGMA integrity_check'), [('ok',)])

        after = dump(self.db, OLD_TABLES)
        for table in ('catalog', 'groceries', 'history'):
            self.assertEqual(after[table], before[table], table)
        self.assertEqual(after['sessions'][0], before['sessions'][0])
        # old store rows are untouched (Walmart is not reset to the seed cadence); only the missing seeds are added
        self.assertEqual(after['stores'][:2], before['stores'])
        self.assertEqual([r[1] for r in after['stores'][2:]], ['Harris Teeter', 'Sam’s Club'])
        self.assertEqual(ddl(self.db, OLD_TABLES), old_ddl)
        self.assertEqual(sorted(schema_of(self.db)), sorted(TABLES))

    def test_old_data_is_served_after_migration(self):
        self.make_old_db()

        def check(server):
            state = server.request('GET', '/api/state', token='old-session-token').json
            self.assertEqual([g['name'] for g in state['groceries']], ['Milk', 'Rice'])
            self.assertEqual([h['id'] for h in state['history']], [2, 1])
            self.assertEqual(state['recipes'], [])
            self.assertEqual({s['name'] for s in state['stores']}, {'Walmart', 'Costco'} | set(SEEDS))
        self.run_app(check)


    def test_dropped_store_sizes_table_is_recreated_empty_and_nothing_else_changes(self):
        self.make_old_db()
        self.run_app()
        before = dump(self.db, [t for t in TABLES if t != 'catalog_store_sizes'])
        sql(self.db, 'DROP TABLE catalog_store_sizes')
        self.assertNotIn('catalog_store_sizes', schema_of(self.db))
        self.run_app()
        self.assertEqual(dump(self.db, [t for t in TABLES if t != 'catalog_store_sizes']), before)
        self.assertEqual(sql(self.db, 'SELECT count(*) FROM catalog_store_sizes'), [(0,)])
        self.assertEqual(schema_of(self.db)['catalog_store_sizes'], EXPECTED['catalog_store_sizes'])


class IdempotenceAndRollbackTests(TempDbCase):
    def test_second_start_changes_nothing_on_a_fresh_database(self):
        self.run_app()
        first = dump(self.db)
        self.run_app()
        self.assertEqual(dump(self.db), first)
        self.assertEqual([r[0] for r in sql(self.db, 'SELECT name FROM stores ORDER BY id')], SEEDS)

    def test_second_start_changes_nothing_on_a_migrated_database(self):
        self.make_old_db()
        self.run_app()
        first = dump(self.db)
        self.run_app()
        self.assertEqual(dump(self.db), first)
        names = [r[0] for r in sql(self.db, 'SELECT name FROM stores')]
        self.assertEqual(sorted(names), sorted(set(names)))

    def test_restoring_the_pre_start_copy_is_a_working_rollback(self):
        self.make_old_db()
        backup = self.tmp / 'pre-start.db'
        shutil.copy2(self.db, backup)
        original = dump(str(backup), OLD_TABLES)

        self.run_app()
        self.run_app()
        self.assertEqual(sorted(schema_of(self.db)), sorted(TABLES))

        shutil.copy2(backup, self.db)  # the documented rollback
        self.assertEqual(sorted(schema_of(self.db)), sorted(OLD_TABLES))
        self.assertEqual(dump(self.db, OLD_TABLES), original)

        def check(server):
            state = server.request('GET', '/api/state', token='old-session-token').json
            self.assertEqual([g['name'] for g in state['groceries']], ['Milk', 'Rice'])
            self.assertEqual(len(state['history']), 2)
        self.run_app(check)
        after = dump(self.db, OLD_TABLES)
        for table in ('catalog', 'groceries', 'history', 'sessions'):
            self.assertEqual(after[table], original[table], table)
        self.assertEqual(after['stores'][:2], original['stores'])


if __name__ == '__main__':
    unittest.main()
