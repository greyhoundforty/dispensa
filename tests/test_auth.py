import re
import unittest

from support import ServerCase, sql

PROTECTED = [
    ('GET', '/api/state'), ('POST', '/api/logout'),
    ('POST', '/api/items'), ('PUT', '/api/items/1'), ('DELETE', '/api/items/1'),
    ('POST', '/api/stores'), ('PUT', '/api/stores/1'), ('POST', '/api/checkout/1'),
    ('GET', '/api/recipes'), ('POST', '/api/recipes'), ('PUT', '/api/recipes/1'),
    ('DELETE', '/api/recipes/1'), ('POST', '/api/recipes/1/shop'),
    ('GET', '/api/meal-plans?start=2030-01-01'), ('PUT', '/api/meal-plans/2030-01-01/dinner'),
    ('DELETE', '/api/meal-plans/2030-01-01/dinner'), ('POST', '/api/meal-plans/shop?start=2030-01-01'),
    ('GET', '/api/does-not-exist'),
]


class AuthTests(ServerCase):
    RESET = False

    def test_every_api_route_needs_a_cookie(self):
        routes = set(PROTECTED)
        examples = {'day': '2030-01-01', 'slot': 'dinner'}
        # Exercise new API operations too, even before they get dedicated fixtures.
        for path, operations in self.api('GET', '/openapi.json', token=None).json['paths'].items():
            if path.startswith('/api/') and path != '/api/login':
                path = re.sub(r'\{([^}]+)\}', lambda m: examples.get(m[1], '1'), path)
                for method in operations.keys() & {'get', 'post', 'put', 'patch', 'delete', 'head', 'options'}:
                    routes.add((method.upper(), path))
        for method, path in sorted(routes):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.api(method, path, token=None).status, 401)

    def test_unknown_cookie_is_rejected(self):
        self.assertEqual(self.api('GET', '/api/state', token='not-a-session').status, 401)

    def test_wrong_password_is_401_and_sets_no_cookie(self):
        r, token = self.server.login('wrong')
        self.assertEqual(r.status, 401)
        self.assertIsNone(token)

    def test_login_needs_a_password_field(self):
        self.assertEqual(self.api('POST', '/api/login', {}, token=None).status, 422)

    def test_login_sets_http_only_session_cookie(self):
        r, token = self.server.login()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.json, {'ok': True})
        cookie = next(h for h in r.headers.get_all('Set-Cookie') if h.startswith('pantry_session='))
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=strict', cookie)
        self.assertNotIn('Secure', cookie)
        self.assertEqual(self.api('GET', '/api/state', token=token).status, 200)

    def test_logout_invalidates_only_that_session(self):
        _, first = self.server.login()
        _, second = self.server.login()
        self.assertNotEqual(first, second)
        self.assertEqual(self.api('POST', '/api/logout', token=first).status, 200)
        self.assertEqual(self.api('GET', '/api/state', token=first).status, 401)
        self.assertEqual(self.api('GET', '/api/state', token=second).status, 200)

    def test_static_files_are_public(self):
        self.assertEqual(self.api('GET', '/', token=None).status, 200)


class EmptyPasswordTests(ServerCase):
    RESET = False
    PASSWORD = ''

    def test_state_is_401(self):
        self.assertEqual(self.api('GET', '/api/state', token=None).status, 401)

    def test_login_is_rejected(self):
        for password in ('', 'test'):
            with self.subTest(password=password):
                r, token = self.server.login(password)
                self.assertEqual(r.status, 401)
                self.assertIsNone(token)

    def test_a_stored_session_does_not_help(self):
        sql(self.db_path, "INSERT INTO sessions VALUES('forged')")
        self.assertEqual(self.api('GET', '/api/state', token='forged').status, 401)


if __name__ == '__main__':
    unittest.main()
