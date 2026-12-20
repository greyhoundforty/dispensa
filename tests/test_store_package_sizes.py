import sqlite3
import unittest

from support import ServerCase


class StoreSizeTests(ServerCase):
    def flour(self, store_id=2):
        self.sql('INSERT INTO catalog(name,category,store_id,package_size,unit) VALUES(?,?,?,?,?)',
                 ('Flour', 'Pantry', store_id, 250, 'g'))
        return self.catalog_id('Flour')

    def put(self, item, store, size):
        return self.api('PUT', f'/api/catalog/{item}/store-sizes/{store}', dict(package_size=size))

    def rows(self):
        return self.sql('SELECT item_id,store_id,package_size FROM catalog_store_sizes ORDER BY item_id,store_id')

    def test_put_creates_then_replaces_one_row(self):
        item = self.flour()
        r = self.put(item, 2, 500)
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        self.assertEqual(self.rows(), [(item, 2, 500.0)])
        r = self.put(item, 2, 750)
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        self.assertEqual(self.rows(), [(item, 2, 750.0)])

    def test_state_lists_store_sizes_ordered_by_store(self):
        item = self.flour()
        self.sql("INSERT INTO catalog(name,category,package_size,unit) VALUES('Salt','Pantry',1,'kg')")
        before = self.state()
        self.assertEqual(sorted(before), ['catalog', 'groceries', 'history', 'recipes', 'stores'])
        self.put(item, 3, 900)
        self.put(item, 1, 300)
        self.put(item, 2, 500)
        catalog = {c['name']: c for c in self.state()['catalog']}
        self.assertEqual(catalog['Flour']['store_sizes'], [dict(store_id=1, package_size=300), dict(store_id=2, package_size=500),
                                                           dict(store_id=3, package_size=900)])
        self.assertEqual(catalog['Salt']['store_sizes'], [])
        self.assertEqual({k: v for k, v in catalog['Flour'].items() if k != 'store_sizes'},
                         dict(id=item, name='Flour', category='Pantry', store_id=2, package_size=250, unit='g'))

    def test_delete_removes_only_the_targeted_override(self):
        item = self.flour()
        self.put(item, 1, 300)
        self.put(item, 2, 500)
        r = self.api('DELETE', f'/api/catalog/{item}/store-sizes/2')
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        self.assertEqual(self.rows(), [(item, 1, 300.0)])
        r = self.api('DELETE', f'/api/catalog/{item}/store-sizes/2')
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        self.assertEqual(self.rows(), [(item, 1, 300.0)])

    def test_invalid_size_is_422_and_changes_nothing(self):
        item = self.flour()
        self.put(item, 2, 500)
        for label, body in [('zero', dict(package_size=0)), ('negative', dict(package_size=-1)), ('missing', {}),
                            ('text', dict(package_size='x'))]:
            with self.subTest(label):
                self.assertEqual(self.api('PUT', f'/api/catalog/{item}/store-sizes/2', body).status, 422)
                self.assertEqual(self.api('PUT', f'/api/catalog/{item}/store-sizes/1', body).status, 422)
        self.assertEqual(self.rows(), [(item, 2, 500.0)])

    def test_unknown_item_or_store_is_404_and_creates_nothing(self):
        item = self.flour()
        for label, item_id, store_id in [('item', 999, 2), ('store', item, 999), ('both', 999, 999)]:
            with self.subTest(label):
                self.assertEqual(self.put(item_id, store_id, 500).status, 404)
                self.assertEqual(self.api('DELETE', f'/api/catalog/{item_id}/store-sizes/{store_id}').status, 404)
        self.assertEqual(self.rows(), [])

    def test_routes_need_a_session(self):
        item = self.flour()
        self.put(item, 2, 500)
        self.assertEqual(self.api('PUT', f'/api/catalog/{item}/store-sizes/2', dict(package_size=1), token=None).status, 401)
        self.assertEqual(self.api('DELETE', f'/api/catalog/{item}/store-sizes/2', token=None).status, 401)
        self.assertEqual(self.rows(), [(item, 2, 500.0)])

    def test_deleting_a_catalog_row_cascades_to_overrides_only(self):
        item = self.flour()
        self.put(item, 2, 500)
        # sql() runs without foreign keys, so open a connection that enforces them like the app does
        c = sqlite3.connect(self.db_path)
        try:
            with c:
                c.execute('PRAGMA foreign_keys=ON')
                c.execute('DELETE FROM catalog WHERE id=?', (item,))
        finally:
            c.close()
        self.assertEqual(self.rows(), [])
        self.assertEqual(len(self.state()['stores']), 3)


class ShoppingWithStoreSizeTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.sql('INSERT INTO catalog(name,category,store_id,package_size,unit) VALUES(?,?,?,?,?)',
                 ('Flour', 'Pantry', 2, 250, 'g'))
        self.item = self.catalog_id('Flour')
        r = self.api('POST', '/api/recipes', dict(name='Bread', servings=1, ingredients=[
            dict(name='Flour', quantity=600, unit='g', item_id=self.item)]))
        self.recipe = r.json['id']

    def shop(self):
        self.sql('DELETE FROM groceries')
        r = self.api('POST', f'/api/recipes/{self.recipe}/shop', dict(servings=1))
        self.assertEqual((r.status, r.json), (200, {'count': 1}))
        [line] = self.state()['groceries']
        return line

    def override(self, store_id, size):
        self.sql('INSERT OR REPLACE INTO catalog_store_sizes VALUES(?,?,?)', (self.item, store_id, size))

    def test_without_override_uses_the_default(self):
        line = self.shop()
        self.assertEqual((line['quantity'], line['package_size'], line['store_id']), (3, 250, 2))

    def test_override_for_the_items_store_is_used(self):
        self.override(2, 500)
        line = self.shop()
        self.assertEqual((line['quantity'], line['package_size'], line['store_id'], line['unit']), (2, 500, 2, 'g'))

    def test_meal_plan_shopping_uses_the_override(self):
        self.override(2, 500)
        self.api('PUT', '/api/meal-plans/2030-01-07/dinner', dict(recipe_id=self.recipe, servings=1))
        r = self.api('POST', '/api/meal-plans/shop?start=2030-01-07')
        self.assertEqual(r.json, {'count': 1})
        [line] = self.state()['groceries']
        self.assertEqual((line['quantity'], line['package_size']), (2, 500))

    def test_override_for_another_store_is_ignored(self):
        self.override(1, 500)
        line = self.shop()
        self.assertEqual((line['quantity'], line['package_size']), (3, 250))

    def test_item_without_a_store_always_uses_the_default(self):
        self.sql('UPDATE catalog SET store_id=NULL WHERE id=?', (self.item,))
        for store_id in (1, 2, 3):
            self.override(store_id, 500)
        line = self.shop()
        self.assertEqual((line['quantity'], line['package_size'], line['store_id']), (3, 250, None))

    def test_checkout_keeps_the_line_size_in_history(self):
        self.override(2, 500)
        line = self.shop()
        self.api('PUT', f"/api/items/{line['id']}", dict(store_id=2, quantity=line['quantity'], done=True,
                                                         package_size=line['package_size'], unit=line['unit']))
        r = self.api('POST', '/api/checkout/2')
        self.assertEqual(r.json, {'count': 1})
        [h] = self.state()['history']
        self.assertEqual((h['quantity'], h['package_size'], h['unit'], h['item_id']), (2, 500, 'g', self.item))
        self.assertEqual(self.state()['groceries'], [])


if __name__ == '__main__':
    unittest.main()
