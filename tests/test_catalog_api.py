import unittest
from datetime import date, timedelta

from support import ServerCase

TODAY = str(date.today())


def store_body(**over):
    return dict(name='Aldi', cadence=10, next_trip='2030-01-01', aisles='Produce,Other') | over


class StateTests(ServerCase):
    RESET = False  # AC3 is about a fresh database

    def test_fresh_database_state(self):
        s = self.state()
        self.assertEqual(set(s), {'recipes', 'stores', 'catalog', 'groceries', 'history'})
        self.assertEqual([(x['name'], x['cadence']) for x in s['stores']],
                         [('Harris Teeter', 7), ('Walmart', 14), ('Sam’s Club', 30)])
        self.assertTrue(all(x['next_trip'] == TODAY for x in s['stores']))
        for key in ('recipes', 'catalog', 'groceries', 'history'):
            self.assertEqual(s[key], [], key)


class ItemTests(ServerCase):
    def test_add_creates_catalog_and_groceries_rows(self):
        self.add_item('Milk', quantity=2, package_size=1.5, unit='L', category='Dairy & eggs', store_id=1)
        s = self.state()
        self.assertEqual(len(s['catalog']), 1)
        self.assertEqual(len(s['groceries']), 1)
        cat, line = s['catalog'][0], s['groceries'][0]
        self.assertEqual((cat['name'], cat['category'], cat['store_id'], cat['package_size'], cat['unit']),
                         ('Milk', 'Dairy & eggs', 1, 1.5, 'L'))
        self.assertEqual((line['name'], line['category'], line['item_id'], line['store_id'], line['quantity'],
                          line['package_size'], line['unit'], line['done']),
                         ('Milk', 'Dairy & eggs', cat['id'], 1, 2, 1.5, 'L', 0))

    def test_name_is_trimmed(self):
        self.add_item('  Eggs  ')
        self.assertEqual(self.state()['catalog'][0]['name'], 'Eggs')

    def test_same_name_in_other_case_reuses_catalog_row(self):
        self.add_item('Milk')
        self.add_item('MILK', quantity=3)
        s = self.state()
        self.assertEqual(len(s['catalog']), 1)
        self.assertEqual(s['catalog'][0]['name'], 'Milk')
        self.assertEqual(len(s['groceries']), 2)
        self.assertEqual({g['item_id'] for g in s['groceries']}, {s['catalog'][0]['id']})

    def test_invalid_input_is_422(self):
        good = dict(name='Milk', quantity=1, package_size=1)
        for label, over in [('zero quantity', dict(quantity=0)), ('negative quantity', dict(quantity=-1)),
                            ('zero package size', dict(package_size=0)),
                            ('negative package size', dict(package_size=-2)), ('empty name', dict(name='')),
                            ('missing quantity', dict(quantity=None))]:
            with self.subTest(label):
                body = {k: v for k, v in (good | over).items() if v is not None}
                self.assertEqual(self.api('POST', '/api/items', body).status, 422)
        s = self.state()
        self.assertEqual((s['catalog'], s['groceries']), ([], []))

    def test_put_changes_quantity_and_done(self):
        gid = self.add_item('Milk')
        r = self.api('PUT', f'/api/items/{gid}', dict(quantity=4, package_size=2, unit='L', done=True))
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        line = self.state()['groceries'][0]
        self.assertEqual((line['quantity'], line['done'], line['package_size'], line['unit']), (4, 1, 2, 'L'))
        self.api('PUT', f'/api/items/{gid}', dict(quantity=4, package_size=2, unit='L', done=False))
        self.assertEqual(self.state()['groceries'][0]['done'], 0)

    def test_put_validation_is_422(self):
        gid = self.add_item('Milk')
        for over in (dict(quantity=0), dict(package_size=0)):
            body = dict(quantity=1, package_size=1) | over
            self.assertEqual(self.api('PUT', f'/api/items/{gid}', body).status, 422)

    def test_delete_removes_groceries_row_but_keeps_catalog(self):
        gid = self.add_item('Milk')
        other = self.add_item('Bread')
        r = self.api('DELETE', f'/api/items/{gid}')
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        s = self.state()
        self.assertEqual([g['id'] for g in s['groceries']], [other])
        self.assertEqual([c['name'] for c in s['catalog']], ['Bread', 'Milk'])

    def test_quirk_put_and_delete_of_missing_id_return_ok(self):
        # Pinned current behavior, not a recommendation: no 404 for unknown ids.
        body = dict(quantity=1, package_size=1)
        self.assertEqual(self.api('PUT', '/api/items/9999', body).json, {'ok': True})
        self.assertEqual(self.api('DELETE', '/api/items/9999').json, {'ok': True})
        self.assertEqual(self.state()['groceries'], [])


class StoreTests(ServerCase):
    def test_add_store(self):
        r = self.api('POST', '/api/stores', store_body())
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        added = self.state()['stores'][-1]
        self.assertEqual((added['name'], added['cadence'], added['next_trip'], added['aisles']),
                         ('Aldi', 10, '2030-01-01', 'Produce,Other'))
        self.assertEqual(len(self.state()['stores']), 4)

    def test_duplicate_name_is_a_server_error_and_changes_nothing(self):
        before = self.state()['stores']
        self.assertEqual(self.api('POST', '/api/stores', store_body(name='Walmart')).status, 500)  # quirk
        self.assertEqual(self.state()['stores'], before)

    def test_invalid_input_is_422(self):
        for label, over in [('cadence 0', dict(cadence=0)), ('cadence 366', dict(cadence=366)),
                            ('malformed next_trip', dict(next_trip='soon')),
                            ('impossible next_trip', dict(next_trip='2030-02-31')), ('empty name', dict(name='')),
                            ('missing aisles', dict(aisles=None))]:
            with self.subTest(label):
                body = {k: v for k, v in store_body(**over).items() if v is not None}
                self.assertEqual(self.api('POST', '/api/stores', body).status, 422)
        self.assertEqual(len(self.state()['stores']), 3)

    def test_cadence_limits_are_accepted(self):
        for i, cadence in enumerate((1, 365)):
            self.assertEqual(self.api('POST', '/api/stores', store_body(name=f'S{i}', cadence=cadence)).status, 200)

    def test_put_updates_fields(self):
        r = self.api('PUT', '/api/stores/2', store_body(name='Costco', cadence=21, aisles='Bulk'))
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        store = next(s for s in self.state()['stores'] if s['id'] == 2)
        self.assertEqual((store['name'], store['cadence'], store['next_trip'], store['aisles']),
                         ('Costco', 21, '2030-01-01', 'Bulk'))

    def test_put_validation_is_422(self):
        self.assertEqual(self.api('PUT', '/api/stores/2', store_body(cadence=0)).status, 422)
        self.assertEqual(self.api('PUT', '/api/stores/2', store_body(next_trip='x')).status, 422)


class CheckoutTests(ServerCase):
    def mark(self, gid, done=True, store_id=1):
        r = self.api('PUT', f'/api/items/{gid}', dict(store_id=store_id, quantity=2, package_size=1,
                                                      unit='item', done=done))
        self.assertEqual(r.status, 200)

    def test_done_items_move_to_history(self):
        bought = self.add_item('Milk', quantity=2, store_id=1)
        second = self.add_item('Eggs', store_id=1)
        self.mark(second)
        kept = self.add_item('Bread', store_id=1)
        elsewhere = self.add_item('Rice', store_id=2)
        self.mark(bought)
        self.mark(elsewhere, store_id=2)
        r = self.api('POST', '/api/checkout/1')
        self.assertEqual((r.status, r.json), (200, {'count': 2}))
        s = self.state()
        self.assertEqual(sorted(g['id'] for g in s['groceries']), sorted([kept, elsewhere]))
        self.assertCountEqual([h['name'] for h in s['history']], ['Milk', 'Eggs'])
        h = next(h for h in s['history'] if h['name'] == 'Milk')
        self.assertEqual((h['name'], h['store'], h['store_id'], h['quantity'], h['purchased_at']),
                         ('Milk', 'Harris Teeter', 1, 2, TODAY))

    def test_checkout_moves_next_trip_by_cadence(self):
        self.mark(self.add_item('Milk', store_id=1))
        self.api('PUT', '/api/stores/1', store_body(name='Harris Teeter', cadence=11, next_trip='2020-01-01'))
        self.api('POST', '/api/checkout/1')
        store = next(s for s in self.state()['stores'] if s['id'] == 1)
        self.assertEqual(store['next_trip'], str(date.today() + timedelta(days=11)))

    def test_checkout_without_done_items_changes_nothing(self):
        self.add_item('Milk', store_id=1)
        self.api('PUT', '/api/stores/1', store_body(name='Harris Teeter', cadence=7, next_trip='2020-01-01'))
        r = self.api('POST', '/api/checkout/1')
        self.assertEqual(r.json, {'count': 0})
        s = self.state()
        self.assertEqual(s['history'], [])
        self.assertEqual(len(s['groceries']), 1)
        self.assertEqual(s['stores'][0]['next_trip'], '2020-01-01')

    def test_store_zero_handles_items_without_a_store(self):
        loose = self.add_item('Batteries')
        self.mark(loose, store_id=None)
        self.mark(self.add_item('Milk', store_id=1), done=False)
        self.api('PUT', '/api/stores/1', store_body(name='Harris Teeter', cadence=7, next_trip='2020-01-01'))
        before = self.state()['stores']
        r = self.api('POST', '/api/checkout/0')
        self.assertEqual(r.json, {'count': 1})
        s = self.state()
        self.assertEqual([g['name'] for g in s['groceries']], ['Milk'])
        self.assertEqual((s['history'][0]['name'], s['history'][0]['store_id'], s['history'][0]['store']),
                         ('Batteries', None, None))
        self.assertEqual(s['stores'], before)

    def test_unknown_store_checks_out_nothing(self):
        self.mark(self.add_item('Milk', store_id=1))
        self.assertEqual(self.api('POST', '/api/checkout/99').json, {'count': 0})
        self.assertEqual(len(self.state()['groceries']), 1)


if __name__ == '__main__':
    unittest.main()
