"""Recipe import from schema.org JSON-LD.

Pages come from a throwaway HTTP server on 127.0.0.1, so no test reaches the
internet. Tests that exercise the address guard use a patched resolver instead.
"""
import json
import os
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from fastapi import HTTPException

from support import REPO, ServerCase

sys.path.insert(0, str(REPO))
import recipes  # noqa: E402

PANCAKES = {
    '@context': 'https://schema.org', '@type': 'Recipe', 'name': 'Fluffy Pancakes', 'recipeYield': '4 servings',
    'recipeIngredient': ['2 cups all-purpose flour', '1 1/2 tbsp sugar', '2 large eggs', '1 pinch of salt'],
    'recipeInstructions': [{'@type': 'HowToStep', 'text': 'Mix the dry ingredients.'},
                           {'@type': 'HowToStep', 'text': 'Whisk in the eggs.'},
                           {'@type': 'HowToStep', 'text': 'Fry until golden.'}],
}


def page(*documents, raw=None):
    scripts = ''.join(f'<script type="application/ld+json">{json.dumps(d)}</script>' for d in documents)
    return f'<html><head><title>x</title>{scripts}{raw or ""}</head><body>Hello</body></html>'.encode()


class Fixtures:
    """A local web server. routes maps a path to (status, headers, body) or a callable taking the handler."""

    def __init__(self):
        self.routes, self.hits = {}, []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                owner.hits.append(self.path)
                try:
                    route = owner.routes.get(self.path.split('?')[0])
                    if route is None:
                        route = (404, {}, b'missing')
                    if callable(route):
                        return route(self)
                    status, headers, body = route
                    headers = {'Content-Type': 'text/html; charset=utf-8', **headers}
                    self.send_response(status)
                    for key, value in headers.items():
                        self.send_header(key, value)
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path):
        return f'http://127.0.0.1:{self.port}{path}'

    def serve(self, path, *documents, **kwargs):
        self.routes[path] = (200, {}, page(*documents, **kwargs))
        return self.url(path)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class ImportCase(ServerCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fixtures = Fixtures()
        cls.addClassCleanup(cls.fixtures.close)

    def setUp(self):
        super().setUp()
        self.fixtures.routes.clear()
        self.fixtures.hits.clear()

    def import_url(self, url, token=True):
        return self.api('POST', '/api/recipes/import', {'url': url}, token)

    def imported(self, *documents, **kwargs):
        url = self.fixtures.serve('/r', *documents, **kwargs)
        r = self.import_url(url)
        self.assertEqual(r.status, 200, r.raw)
        return r.json


class RecipeImportTests(ImportCase):
    ENV = {'PANTRY_ALLOW_PRIVATE_URLS': '1'}

    maxDiff = None

    def test_imports_recipe_fields(self):  # AC1
        url = self.fixtures.serve('/pancakes.html', PANCAKES)
        r = self.import_url(url)
        self.assertEqual(r.status, 200, r.raw)
        self.assertEqual(r.json, {
            'name': 'Fluffy Pancakes', 'servings': 4, 'source_url': url,
            'instructions': 'Mix the dry ingredients.\nWhisk in the eggs.\nFry until golden.',
            'ingredients': [
                {'name': 'all-purpose flour', 'quantity': 2, 'unit': 'cup', 'item_id': None},
                {'name': 'sugar', 'quantity': 1.5, 'unit': 'tbsp', 'item_id': None},
                {'name': 'large eggs', 'quantity': 2, 'unit': 'item', 'item_id': None},
                {'name': 'salt', 'quantity': 1, 'unit': 'pinch', 'item_id': None},
            ]})

    def test_import_saves_nothing_until_the_user_saves(self):  # AC2
        before = self.state()
        data = self.imported(PANCAKES)
        self.assertEqual(self.sql('SELECT count(*) FROM recipes'), [(0,)])
        self.assertEqual(self.sql('SELECT count(*) FROM catalog'), [(0,)])
        self.assertEqual(self.api('GET', '/api/recipes').json, [])
        self.assertEqual(self.state(), before)
        r = self.api('POST', '/api/recipes', data)
        self.assertEqual(r.status, 200, r.raw)
        self.assertEqual(self.sql('SELECT name, source_url FROM recipes'),
                         [('Fluffy Pancakes', data['source_url'])])

    def test_imported_draft_saves_after_edit(self):  # AC10 server side: the draft is a valid POST /api/recipes body
        data = self.imported(PANCAKES)
        data['ingredients'][0]['quantity'] = 3
        r = self.api('POST', '/api/recipes', data)
        self.assertEqual(r.status, 200, r.raw)
        self.assertEqual(self.api('GET', '/api/recipes').json[0]['ingredients'][0]['quantity'], 3)

    def test_top_level_recipe_and_default_servings(self):  # AC3
        data = self.imported({'@type': 'Recipe', 'name': 'Toast', 'recipeIngredient': ['1 slice bread']})
        self.assertEqual((data['name'], data['servings'], data['instructions']), ('Toast', 2, ''))
        self.assertEqual(data['ingredients'], [{'name': 'bread', 'quantity': 1, 'unit': 'slice', 'item_id': None}])

    def test_multiple_types(self):  # AC3
        data = self.imported({'@type': ['Recipe', 'NewsArticle'], 'name': 'Soup', 'recipeYield': 6,
                              'recipeIngredient': ['1 onion']})
        self.assertEqual((data['name'], data['servings']), ('Soup', 6))

    def test_graph(self):  # AC3
        data = self.imported({'@context': 'https://schema.org', '@graph': [
            {'@type': 'WebSite', 'name': 'Site'}, {'@type': 'Organization', 'name': 'Org'},
            dict(PANCAKES, **{'@type': 'Recipe'})]})
        self.assertEqual(data['name'], 'Fluffy Pancakes')

    def test_json_array_of_documents(self):  # AC3
        data = self.imported([{'@type': 'WebPage'}, PANCAKES])
        self.assertEqual(data['name'], 'Fluffy Pancakes')

    def test_instruction_formats(self):  # AC3
        cases = [
            ('Mix.\nBake.', 'Mix.\nBake.'),
            (['Mix.', 'Bake.'], 'Mix.\nBake.'),
            ([{'@type': 'HowToStep', 'text': 'Mix.'}, {'@type': 'HowToStep', 'text': 'Bake.'}], 'Mix.\nBake.'),
            ([{'@type': 'HowToSection', 'name': 'Batter', 'itemListElement': [
                {'@type': 'HowToStep', 'text': 'Mix.'}]}, {'@type': 'HowToStep', 'text': 'Bake.'}], 'Mix.\nBake.'),
            ('<p>Mix &amp; rest.</p><p>Bake.</p>', 'Mix & rest.\nBake.'),
        ]
        for instructions, expected in cases:
            with self.subTest(instructions=instructions):
                data = self.imported({'@type': 'Recipe', 'name': 'X', 'recipeIngredient': ['1 egg'],
                                      'recipeInstructions': instructions})
                self.assertEqual(data['instructions'], expected)

    def test_json_content_type(self):  # AC3
        self.fixtures.routes['/r.json'] = (200, {'Content-Type': 'application/ld+json'}, json.dumps(PANCAKES).encode())
        r = self.import_url(self.fixtures.url('/r.json'))
        self.assertEqual((r.status, r.json['name']), (200, 'Fluffy Pancakes'))

    def test_missing_metadata(self):  # AC4
        self.fixtures.routes['/none'] = (200, {}, b'<html><body>No data</body></html>')
        self.fixtures.routes['/other'] = (200, {}, page({'@type': 'Article', 'name': 'News'}))
        self.fixtures.routes['/broken'] = (200, {}, b'<script type="application/ld+json">{not json</script>')
        self.fixtures.routes['/deep'] = (200, {}, b'<script type="application/ld+json">' + b'[' * 200000 + b'</script>')
        for path in ('/none', '/other', '/broken', '/deep'):
            with self.subTest(path=path):
                r = self.import_url(self.fixtures.url(path))
                self.assertEqual((r.status, r.json), (422, {'detail': 'No schema.org Recipe metadata found'}))

    def test_rejects_other_schemes(self):  # AC5
        for url in ('file:///etc/passwd', 'ftp://example.com', 'javascript:alert(1)', 'example.com', 'http://'):
            with self.subTest(url=url):
                self.assertEqual(self.import_url(url).status, 422)
        self.assertEqual(self.api('POST', '/api/recipes/import', {}).status, 422)

    def test_follows_up_to_three_redirects(self):  # AC7
        self.fixtures.serve('/end', PANCAKES)
        for here, there in (('/a', '/b'), ('/b', '/c'), ('/c', '/end')):
            self.fixtures.routes[here] = (302, {'Location': there}, b'')
        r = self.import_url(self.fixtures.url('/a'))
        self.assertEqual((r.status, r.json['name']), (200, 'Fluffy Pancakes'))
        self.assertEqual(r.json['source_url'], self.fixtures.url('/a'))

    def test_rejects_a_fourth_redirect(self):  # AC7
        self.fixtures.serve('/end', PANCAKES)
        for here, there in (('/a', '/b'), ('/b', '/c'), ('/c', '/d'), ('/d', '/end')):
            self.fixtures.routes[here] = (302, {'Location': there}, b'')
        self.assertEqual(self.import_url(self.fixtures.url('/a')).status, 422)
        self.assertNotIn('/end', self.fixtures.hits)

    def test_rejects_redirect_loops(self):  # AC7
        self.fixtures.routes['/loop'] = (301, {'Location': '/loop'}, b'')
        self.assertEqual(self.import_url(self.fixtures.url('/loop')).status, 422)

    def test_rejects_large_pages(self):  # AC8
        self.fixtures.routes['/declared'] = (200, {}, b'x' * (1024 * 1024 + 1))

        def streamed(h):
            h.send_response(200)
            h.send_header('Content-Type', 'text/html')
            h.send_header('Connection', 'close')
            h.end_headers()
            for _ in range(32):
                h.wfile.write(b'x' * 65536)
            h.close_connection = True
        self.fixtures.routes['/streamed'] = streamed
        for path in ('/declared', '/streamed'):
            with self.subTest(path=path):
                self.assertEqual(self.import_url(self.fixtures.url(path)).status, 422)

    def test_accepts_page_just_under_the_limit(self):  # AC8
        filler = b'<!--' + b'x' * (1024 * 1024 - 20000) + b'-->'
        self.fixtures.routes['/big'] = (200, {}, filler + page(PANCAKES))
        self.assertEqual(self.import_url(self.fixtures.url('/big')).status, 200)

    def test_times_out_slow_sites(self):  # AC8
        self.fixtures.routes['/slow'] = lambda h: time.sleep(7)
        started = time.monotonic()
        r = self.import_url(self.fixtures.url('/slow'))
        self.assertIn(r.status, (502, 504))
        self.assertLess(time.monotonic() - started, 7)

    def test_times_out_slow_dripping_sites(self):  # AC8
        def drip(h):
            h.send_response(200)
            h.send_header('Content-Type', 'text/html')
            h.end_headers()
            for _ in range(14):
                h.wfile.write(b' ')
                h.wfile.flush()
                time.sleep(0.5)
        self.fixtures.routes['/drip'] = drip
        started = time.monotonic()
        self.assertEqual(self.import_url(self.fixtures.url('/drip')).status, 504)
        self.assertLess(time.monotonic() - started, 7)

    def test_times_out_sites_that_drip_headers(self):  # AC8
        def drip(h):
            h.wfile.write(b'HTTP/1.1 200 OK\r\n')
            for n in range(14):
                h.wfile.write(f'X-A{n}: b\r\n'.encode())
                h.wfile.flush()
                time.sleep(0.5)
        self.fixtures.routes['/headers'] = drip
        started = time.monotonic()
        self.assertEqual(self.import_url(self.fixtures.url('/headers')).status, 504)
        self.assertLess(time.monotonic() - started, 7)

    def test_rejects_other_content_types(self):  # AC8
        for kind in ('image/png', 'text/plain', 'application/pdf'):
            with self.subTest(kind=kind):
                self.fixtures.routes['/t'] = (200, {'Content-Type': kind}, page(PANCAKES))
                self.assertEqual(self.import_url(self.fixtures.url('/t')).status, 422)

    def test_site_errors_are_not_server_errors(self):
        self.assertEqual(self.import_url(self.fixtures.url('/nope')).status, 502)

    def test_requires_login(self):  # AC9
        url = self.fixtures.serve('/r', PANCAKES)
        self.assertEqual(self.import_url(url, token=None).status, 401)
        self.assertEqual(self.import_url(url, token='bad').status, 401)
        self.assertEqual(self.fixtures.hits, [])


class RecipeImportGuardTests(ImportCase):
    """Default configuration: loopback and private addresses are refused."""

    def test_blocks_private_addresses_without_connecting(self):  # AC6
        self.fixtures.serve('/r', PANCAKES)
        for url in (self.fixtures.url('/r'), 'http://127.0.0.1', 'http://localhost', 'http://10.0.0.1',
                    'http://192.168.1.1', 'http://172.16.0.1', 'http://169.254.169.254',
                    'http://169.254.169.254/latest/meta-data/', 'http://0.0.0.0', 'http://[::1]/',
                    'http://[::ffff:127.0.0.1]/', 'http://224.0.0.1', 'http://2130706433/'):
            with self.subTest(url=url):
                self.assertEqual(self.import_url(url).status, 422)
        self.assertEqual(self.fixtures.hits, [])


class AddressGuardTests(unittest.TestCase):
    """fetch_page with a fake resolver: public.test is 93.184.216.34, internal.test is 192.168.1.5."""
    NAMES = {'public.test': '93.184.216.34', 'internal.test': '192.168.1.5', 'loopback.test': '127.0.0.1'}

    def setUp(self):
        self.fixtures = Fixtures()
        self.addCleanup(self.fixtures.close)
        self.dialled = []
        env = {k: v for k, v in os.environ.items() if k != 'PANTRY_ALLOW_PRIVATE_URLS'}
        for patcher in (mock.patch.dict(os.environ, env, clear=True),
                        mock.patch('recipes.socket.getaddrinfo', self.getaddrinfo),
                        mock.patch('recipes.dial', self.dial)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def getaddrinfo(self, host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (self.NAMES.get(host, host), port))]

    def dial(self, ips, port, deadline):
        self.dialled.append(ips)
        return socket.create_connection(('127.0.0.1', self.fixtures.port), deadline - time.monotonic())

    def fetch(self, url):
        with self.assertRaises(HTTPException) as caught:
            recipes.fetch_page(url)
        return caught.exception

    def test_connects_only_to_the_validated_address(self):
        self.fixtures.serve('/r', PANCAKES)
        kind, text = recipes.fetch_page('http://public.test/r')
        self.assertEqual(kind, 'text/html')
        self.assertEqual(self.dialled, [['93.184.216.34']])

    def test_redirect_to_a_private_address_is_aborted(self):  # AC7
        for target in ('http://internal.test/r', 'http://10.0.0.5/r', 'http://127.0.0.1/r', 'http://169.254.169.254/',
                       'http://loopback.test/r'):
            with self.subTest(target=target):
                self.dialled.clear()
                self.fixtures.routes['/start'] = (302, {'Location': target}, b'')
                self.assertEqual(self.fetch('http://public.test/start').status_code, 422)
                self.assertEqual(self.dialled, [['93.184.216.34']])

    def test_name_resolving_to_a_private_address_is_refused(self):  # AC6
        self.assertEqual(self.fetch('http://internal.test/r').status_code, 422)
        self.assertEqual(self.dialled, [])

    def test_any_private_answer_blocks_the_name(self):  # AC6
        with mock.patch('recipes.socket.getaddrinfo', lambda host, port, *a, **k: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('10.0.0.1', port))]):
            self.assertEqual(self.fetch('http://mixed.test/r').status_code, 422)
        self.assertEqual(self.dialled, [])

    def test_redirect_limit_counts_hops(self):  # AC7
        self.fixtures.serve('/end', PANCAKES)
        for here, there in (('/a', '/b'), ('/b', '/c'), ('/c', '/d'), ('/d', '/end')):
            self.fixtures.routes[here] = (302, {'Location': there}, b'')
        self.assertEqual(self.fetch('http://public.test/a').status_code, 422)
        self.assertNotIn('/end', self.fixtures.hits)


class IngredientParsingTests(unittest.TestCase):
    def test_parse(self):
        cases = {
            '2 cups flour': ('flour', 2, 'cup'),
            '1½ tsp salt': ('salt', 1.5, 'tsp'),
            '½ cup milk': ('milk', 0.5, 'cup'),
            '3/4 lb butter': ('butter', 0.75, 'lb'),
            '250g sugar': ('sugar', 250, 'g'),
            '2-3 cloves garlic': ('garlic', 2, 'clove'),
            '1 tablespoon of olive oil': ('olive oil', 1, 'tbsp'),
            '4 eggs': ('eggs', 4, 'item'),
            'Salt to taste': ('Salt to taste', 1, 'item'),
            '1 egg &amp; 1 yolk': ('egg & 1 yolk', 1, 'item'),
        }
        for line, (name, quantity, unit) in cases.items():
            with self.subTest(line=line):
                self.assertEqual(recipes.parse_ingredient(line), dict(name=name, quantity=quantity, unit=unit, item_id=None))

    def test_servings(self):
        for value, expected in (('4 servings', 4), (['6', '6 people'], 6), (12, 12), ('', 2), (None, 2), ('many', 2),
                                (0, 1), ('0', 1)):
            with self.subTest(value=value):
                self.assertEqual(recipes.parse_servings(value), expected)


if __name__ == '__main__':
    unittest.main()
