import json
import unittest
from math import ceil

from support import ServerCase


def recipe_body(**over):
    return dict(name='Pancakes', servings=2, instructions='Mix.',
                ingredients=[dict(name='Flour', quantity=300, unit='g')]) | over


class RecipeTests(ServerCase):
    def create(self, **over):
        r = self.api('POST', '/api/recipes', recipe_body(**over))
        self.assertEqual(r.status, 200, r.raw)
        return r.json['id']

    def test_create_and_read_back(self):
        rid = self.create(source_url='https://example.com/pancakes')
        self.assertEqual(rid, 1)
        for recipes in (self.api('GET', '/api/recipes').json, self.state()['recipes']):
            self.assertEqual(len(recipes), 1)
            r = recipes[0]
            self.assertEqual((r['id'], r['name'], r['servings'], r['instructions']), (rid, 'Pancakes', 2, 'Mix.'))
            self.assertEqual(r['source_url'], 'https://example.com/pancakes')
            [ing] = r['ingredients']
            self.assertEqual((ing['name'], ing['quantity'], ing['unit']), ('Flour', 300, 'g'))
            self.assertEqual(ing['item_id'], self.catalog_id('Flour'))

    def test_library_is_sorted_by_name_ignoring_case(self):
        self.create(name='waffles')
        self.create(name='Bagels')
        self.create(name='Crepes')
        self.assertEqual([r['name'] for r in self.api('GET', '/api/recipes').json], ['Bagels', 'Crepes', 'waffles'])

    def test_text_is_trimmed_and_url_is_normalised(self):
        rid = self.create(name='  Pancakes  ', source_url='https://example.com')
        r = self.api('GET', '/api/recipes').json[0]
        self.assertEqual((r['id'], r['name'], r['source_url']), (rid, 'Pancakes', 'https://example.com/'))

    def test_update(self):
        rid = self.create()
        body = recipe_body(name='Crepes', servings=4, instructions='Whisk.',
                           ingredients=[dict(name='Eggs', quantity=3, unit='item')])
        r = self.api('PUT', f'/api/recipes/{rid}', body)
        self.assertEqual((r.status, r.json), (200, {'id': rid}))
        [recipe] = self.api('GET', '/api/recipes').json
        self.assertEqual((recipe['name'], recipe['servings'], recipe['instructions']), ('Crepes', 4, 'Whisk.'))
        self.assertEqual([i['name'] for i in recipe['ingredients']], ['Eggs'])

    def test_delete(self):
        rid = self.create()
        r = self.api('DELETE', f'/api/recipes/{rid}')
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        self.assertEqual(self.api('GET', '/api/recipes').json, [])
        self.assertEqual(self.state()['recipes'], [])

    def test_validation_is_422(self):
        ing = dict(name='Flour', quantity=300, unit='g')
        for label, over in [('no ingredients', dict(ingredients=[])),
                            ('zero servings', dict(servings=0)),
                            ('bad source url', dict(source_url='not a url')),
                            ('zero quantity', dict(ingredients=[ing | dict(quantity=0)])),
                            ('empty name', dict(name='')),
                            ('empty unit', dict(ingredients=[ing | dict(unit='')]))]:
            with self.subTest(label):
                self.assertEqual(self.api('POST', '/api/recipes', recipe_body(**over)).status, 422)
        self.assertEqual(self.api('GET', '/api/recipes').json, [])

    def test_update_validates_too(self):
        rid = self.create()
        self.assertEqual(self.api('PUT', f'/api/recipes/{rid}', recipe_body(servings=0)).status, 422)

    def test_unknown_id_is_404(self):
        self.assertEqual(self.api('PUT', '/api/recipes/99', recipe_body()).status, 404)
        self.assertEqual(self.api('DELETE', '/api/recipes/99').status, 404)
        self.assertEqual(self.api('POST', '/api/recipes/99/shop', dict(servings=1)).status, 404)
        self.assertEqual(self.sql('SELECT count(*) FROM catalog'), [(0,)])

    def test_new_ingredient_creates_catalog_item_with_category_other(self):
        self.create(ingredients=[dict(name='Flour', quantity=300, unit='g')])
        [item] = self.state()['catalog']
        self.assertEqual((item['name'], item['category'], item['unit'], item['package_size'], item['store_id']),
                         ('Flour', 'Other', 'g', 1, None))

    def test_ingredient_name_matches_catalog_ignoring_case(self):
        self.add_item('Flour', unit='g', category='Pantry')
        self.create(ingredients=[dict(name='FLOUR', quantity=1, unit='g')])
        [item] = self.state()['catalog']
        self.assertEqual((item['name'], item['category']), ('Flour', 'Pantry'))

    def test_existing_item_id_is_used(self):
        self.add_item('Flour', unit='g')
        item_id = self.catalog_id('Flour')
        self.create(ingredients=[dict(name='Anything', quantity=1, unit='G', item_id=item_id)])
        self.assertEqual(len(self.state()['catalog']), 1)
        self.assertEqual(self.api('GET', '/api/recipes').json[0]['ingredients'][0]['item_id'], item_id)

    def test_unit_mismatch_is_409_and_saves_nothing(self):
        self.add_item('Flour', unit='g')
        item_id = self.catalog_id('Flour')
        body = recipe_body(ingredients=[dict(name='Sugar', quantity=1, unit='g'),
                                        dict(name='Flour', quantity=1, unit='cup', item_id=item_id)])
        self.assertEqual(self.api('POST', '/api/recipes', body).status, 409)
        self.assertEqual(self.api('GET', '/api/recipes').json, [])
        self.assertEqual([c['name'] for c in self.state()['catalog']], ['Flour'])

    def test_unit_mismatch_by_name_is_409(self):
        self.add_item('Flour', unit='g')
        body = recipe_body(ingredients=[dict(name='Flour', quantity=1, unit='cup')])
        self.assertEqual(self.api('POST', '/api/recipes', body).status, 409)

    def test_unknown_item_id_is_422(self):
        body = recipe_body(ingredients=[dict(name='Flour', quantity=1, unit='g', item_id=9999)])
        self.assertEqual(self.api('POST', '/api/recipes', body).status, 422)


class RecipeShoppingTests(ServerCase):
    def catalog(self, name, package_size, unit):
        self.sql('INSERT INTO catalog(name,category,package_size,unit) VALUES(?,?,?,?)',
                 (name, 'Pantry', package_size, unit))
        return self.catalog_id(name)

    def create(self, ingredients, servings=2):
        r = self.api('POST', '/api/recipes', dict(name='R', servings=servings, ingredients=ingredients))
        self.assertEqual(r.status, 200, r.raw)
        return r.json['id']

    def test_scaled_amounts_round_up_to_whole_packages(self):
        flour = self.catalog('Flour', 250, 'g')
        sugar = self.catalog('Sugar', 1000, 'g')
        rid = self.create([dict(name='Flour', quantity=300, unit='g', item_id=flour),
                           dict(name='Sugar', quantity=100, unit='g', item_id=sugar)])
        r = self.api('POST', f'/api/recipes/{rid}/shop', dict(servings=4))  # double
        self.assertEqual((r.status, r.json), (200, {'count': 2}))
        groceries = self.state()['groceries']
        self.assertEqual(len(groceries), r.json['count'])
        lines = {g['item_id']: g for g in groceries}
        self.assertEqual(lines[flour]['quantity'], ceil(600 / 250))  # 3
        self.assertEqual(lines[sugar]['quantity'], 1)
        self.assertEqual((lines[flour]['package_size'], lines[flour]['unit'], lines[flour]['done']), (250, 'g', 0))

    def test_exact_multiple_does_not_round_up(self):
        flour = self.catalog('Flour', 250, 'g')
        rid = self.create([dict(name='Flour', quantity=250, unit='g', item_id=flour)], servings=1)
        self.api('POST', f'/api/recipes/{rid}/shop', dict(servings=2))
        self.assertEqual(self.state()['groceries'][0]['quantity'], 2)

    def test_ingredients_sharing_an_item_make_one_line(self):
        flour = self.catalog('Flour', 250, 'g')
        rid = self.create([dict(name='Flour', quantity=300, unit='g', item_id=flour),
                           dict(name='More flour', quantity=50, unit='g', item_id=flour)])
        r = self.api('POST', f'/api/recipes/{rid}/shop', dict(servings=4))
        self.assertEqual(r.json, {'count': 1})
        [line] = self.state()['groceries']
        self.assertEqual(line['quantity'], ceil(700 / 250))  # 3, rounding each ingredient separately would give 4

    def flour(self):
        flour = self.catalog('Flour', 250, 'g')
        self.sql('UPDATE catalog SET store_id=2 WHERE id=?', (flour,))
        return flour

    def shop(self, rid, servings=2):
        r = self.api('POST', f'/api/recipes/{rid}/shop', dict(servings=servings))
        self.assertEqual((r.status, r.json), (200, {'count': 1}))

    def lines(self):
        return [(g['item_id'], g['store_id'], g['package_size'], g['quantity'], g['done'])
                for g in self.state()['groceries']]

    def test_repeat_shopping_adds_to_the_same_line(self):
        flour = self.flour()
        rid = self.create([dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        for _ in range(2):
            self.shop(rid)
        self.assertEqual(self.lines(), [(flour, 2, 250, 2, 0)])

    def test_two_recipes_with_the_same_item_make_one_line(self):
        flour = self.flour()
        a = self.create([dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        b = self.create([dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        self.shop(a)
        self.shop(b)
        self.assertEqual(self.lines(), [(flour, 2, 250, 2, 0)])

    def test_different_item_store_or_package_size_stay_separate(self):
        flour = self.flour()
        sugar = self.catalog('Sugar', 1000, 'g')
        rid = self.create([dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        sid = self.create([dict(name='Sugar', quantity=100, unit='g', item_id=sugar)])
        self.shop(rid)
        self.shop(sid)
        self.assertEqual(self.lines(), [(flour, 2, 250, 1, 0), (sugar, None, 1000, 1, 0)])
        self.sql('UPDATE catalog SET store_id=1 WHERE id=?', (flour,))
        self.shop(rid)
        self.sql('UPDATE catalog SET package_size=500 WHERE id=?', (flour,))
        self.shop(rid)
        self.assertEqual(self.lines(), [(flour, 2, 250, 1, 0), (sugar, None, 1000, 1, 0),
                                        (flour, 1, 250, 1, 0), (flour, 1, 500, 1, 0)])

    def test_done_line_is_not_merged_into(self):
        flour = self.flour()
        rid = self.create([dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        self.shop(rid)
        [(line_id,)] = self.sql('SELECT id FROM groceries')
        r = self.api('PUT', f'/api/items/{line_id}',
                     dict(store_id=2, quantity=1, done=True, package_size=250, unit='g'))
        self.assertEqual(r.status, 200, r.raw)
        self.shop(rid)
        self.assertEqual(self.lines(), [(flour, 2, 250, 1, 1), (flour, 2, 250, 1, 0)])

    def test_manual_open_line_takes_the_recipe_packages(self):
        flour = self.flour()
        self.add_item('Flour', quantity=3, package_size=250, unit='g', store_id=2)
        before = self.state()['groceries'][0]
        rid = self.create([dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        self.shop(rid)
        [after] = self.state()['groceries']
        self.assertEqual(after, before | dict(quantity=4))

    def test_packages_go_to_the_lowest_id_when_lines_already_repeat(self):
        flour = self.flour()
        self.add_item('Flour', quantity=1, package_size=250, unit='g', store_id=2)
        self.sql("""INSERT INTO groceries(item_id, store_id, quantity, package_size, unit)
                    VALUES (?,2,5,250,'g')""", (flour,))
        rid = self.create([dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        self.shop(rid)
        self.assertEqual([(g['quantity']) for g in self.state()['groceries']], [2, 5])

    def test_checkout_writes_the_merged_quantity_to_history(self):
        flour = self.flour()
        rid = self.create([dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        self.shop(rid)
        self.shop(rid)
        [(line_id,)] = self.sql('SELECT id FROM groceries')
        self.api('PUT', f'/api/items/{line_id}',
                 dict(store_id=2, quantity=2, done=True, package_size=250, unit='g'))
        self.assertEqual(self.api('POST', '/api/checkout/2').status, 200)
        self.assertEqual(self.sql('SELECT item_id, store_id, quantity, package_size, unit FROM history'),
                         [(flour, 2, 2, 250, 'g')])
        self.assertEqual(self.state()['groceries'], [])

    def test_shop_routes_need_a_session(self):
        rid = self.create([dict(name='Flour', quantity=1, unit='g')])
        self.assertEqual(self.api('POST', f'/api/recipes/{rid}/shop', dict(servings=1), token=None).status, 401)
        self.assertEqual(self.api('POST', f'/api/meal-plans/shop?start=2030-01-07', token=None).status, 401)
        self.assertEqual(self.state()['groceries'], [])

    def test_shop_validates_servings(self):
        rid = self.create([dict(name='Flour', quantity=1, unit='g')])
        for body in (dict(servings=0), dict(servings=-1), {}):
            self.assertEqual(self.api('POST', f'/api/recipes/{rid}/shop', body).status, 422)
        self.assertEqual(self.state()['groceries'], [])

    def test_stored_ingredients_are_json(self):
        rid = self.create([dict(name='Flour', quantity=1, unit='g')])
        [(raw,)] = self.sql('SELECT ingredients FROM recipes WHERE id=?', (rid,))
        self.assertEqual(json.loads(raw)[0]['name'], 'Flour')


if __name__ == '__main__':
    unittest.main()
