import unittest
from datetime import date, timedelta

from support import ServerCase

START = date(2030, 1, 7)


def day(offset):
    return str(START + timedelta(days=offset))


class MealPlanTests(ServerCase):
    def recipe(self, name='Pancakes', servings=2, ingredients=None):
        ingredients = ingredients or [dict(name='Flour', quantity=300, unit='g')]
        r = self.api('POST', '/api/recipes', dict(name=name, servings=servings, ingredients=ingredients))
        self.assertEqual(r.status, 200, r.raw)
        return r.json['id']

    def plan(self, d, slot, recipe_id, servings=2):
        return self.api('PUT', f'/api/meal-plans/{d}/{slot}', dict(recipe_id=recipe_id, servings=servings))

    def week(self, start=START):
        return self.api('GET', f'/api/meal-plans?start={start}').json

    def test_put_sets_a_slot(self):
        rid = self.recipe()
        r = self.plan(day(0), 'dinner', rid, servings=3)
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        self.assertEqual(self.week(), [dict(day=day(0), slot='dinner', recipe_id=rid, servings=3)])

    def test_second_put_replaces_the_slot(self):
        first, second = self.recipe('A'), self.recipe('B')
        self.assertEqual(self.plan(day(0), 'lunch', first).status, 200)
        self.assertEqual(self.week()[0]['recipe_id'], first)
        self.assertEqual(self.plan(day(0), 'lunch', second, servings=5).status, 200)
        self.assertEqual(self.week(), [dict(day=day(0), slot='lunch', recipe_id=second, servings=5)])
        self.assertEqual(self.sql('SELECT count(*) FROM meal_plans'), [(1,)])

    def test_slots_are_independent(self):
        rid = self.recipe()
        for slot in ('breakfast', 'lunch', 'dinner'):
            self.assertEqual(self.plan(day(0), slot, rid).status, 200)
        self.assertEqual(sorted(p['slot'] for p in self.week()), ['breakfast', 'dinner', 'lunch'])

    def test_invalid_slot_and_date_are_422(self):
        rid = self.recipe()
        self.assertEqual(self.plan(day(0), 'brunch', rid).status, 422)
        self.assertEqual(self.plan('2030-13-45', 'dinner', rid).status, 422)
        self.assertEqual(self.plan('tomorrow', 'dinner', rid).status, 422)
        self.assertEqual(self.api('DELETE', f'/api/meal-plans/{day(0)}/brunch').status, 422)
        self.assertEqual(self.api('DELETE', '/api/meal-plans/nope/dinner').status, 422)
        self.assertEqual(self.sql('SELECT count(*) FROM meal_plans'), [(0,)])

    def test_invalid_body_is_422(self):
        rid = self.recipe()
        for body in (dict(recipe_id=rid, servings=0), dict(recipe_id=0, servings=1), dict(servings=1)):
            self.assertEqual(self.api('PUT', f'/api/meal-plans/{day(0)}/dinner', body).status, 422)

    def test_unknown_recipe_is_404(self):
        self.assertEqual(self.plan(day(0), 'dinner', 99).status, 404)
        self.assertEqual(self.sql('SELECT count(*) FROM meal_plans'), [(0,)])

    def test_get_returns_seven_days_from_start(self):
        rid = self.recipe()
        for offset in (-1, 0, 3, 6, 7):
            self.assertEqual(self.plan(day(offset), 'dinner', rid).status, 200)
        self.assertEqual([p['day'] for p in self.week()], [day(0), day(3), day(6)])

    def test_get_needs_a_valid_start(self):
        self.assertEqual(self.api('GET', '/api/meal-plans').status, 422)
        self.assertEqual(self.api('GET', '/api/meal-plans?start=soon').status, 422)

    def test_get_orders_by_day(self):
        rid = self.recipe()
        for offset in (5, 1, 3):
            self.assertEqual(self.plan(day(offset), 'dinner', rid).status, 200)
        self.assertEqual([p['day'] for p in self.week()], [day(1), day(3), day(5)])

    def test_delete_clears_the_slot_only(self):
        rid = self.recipe()
        self.plan(day(0), 'dinner', rid)
        self.plan(day(0), 'lunch', rid)
        self.assertEqual(len(self.week()), 2)
        r = self.api('DELETE', f'/api/meal-plans/{day(0)}/dinner')
        self.assertEqual((r.status, r.json), (200, {'ok': True}))
        self.assertEqual([p['slot'] for p in self.week()], ['lunch'])
        self.assertEqual(self.api('DELETE', f'/api/meal-plans/{day(0)}/dinner').json, {'ok': True})

    def test_deleting_a_recipe_removes_its_meal_plans(self):
        keep, drop = self.recipe('Keep'), self.recipe('Drop')
        self.plan(day(0), 'dinner', drop)
        self.plan(day(1), 'dinner', drop)
        self.plan(day(2), 'dinner', keep)
        self.assertEqual(len(self.week()), 3)
        self.assertEqual(self.api('DELETE', f'/api/recipes/{drop}').status, 200)
        self.assertEqual([(p['day'], p['recipe_id']) for p in self.week()], [(day(2), keep)])
        self.assertEqual(self.sql('SELECT count(*) FROM meal_plans'), [(1,)])


class MealPlanShoppingTests(ServerCase):
    def catalog(self, name, package_size, unit):
        self.sql('INSERT INTO catalog(name,category,package_size,unit) VALUES(?,?,?,?)',
                 (name, 'Pantry', package_size, unit))
        return self.catalog_id(name)

    def recipe(self, name, servings, ingredients):
        r = self.api('POST', '/api/recipes', dict(name=name, servings=servings, ingredients=ingredients))
        self.assertEqual(r.status, 200, r.raw)
        return r.json['id']

    def plan(self, d, slot, recipe_id, servings):
        r = self.api('PUT', f'/api/meal-plans/{d}/{slot}', dict(recipe_id=recipe_id, servings=servings))
        self.assertEqual(r.status, 200)

    def test_week_shopping_scales_by_planned_servings_and_ignores_other_weeks(self):
        flour = self.catalog('Flour', 250, 'g')
        egg = self.catalog('Egg', 6, 'item')
        pancakes = self.recipe('Pancakes', 2, [dict(name='Flour', quantity=300, unit='g', item_id=flour),
                                              dict(name='Egg', quantity=2, unit='item', item_id=egg)])
        cake = self.recipe('Cake', 4, [dict(name='Flour', quantity=200, unit='g', item_id=flour)])
        self.plan(day(0), 'breakfast', pancakes, 4)    # flour 600, egg 4
        self.plan(day(6), 'dinner', cake, 8)           # flour 400
        self.plan(day(-1), 'dinner', cake, 400)        # outside the week
        self.plan(day(7), 'dinner', pancakes, 400)     # outside the week
        r = self.api('POST', f'/api/meal-plans/shop?start={START}')
        self.assertEqual((r.status, r.json), (200, {'count': 2}))
        groceries = self.state()['groceries']
        self.assertEqual(len(groceries), r.json['count'])
        lines = {g['item_id']: g['quantity'] for g in groceries}
        self.assertEqual(lines, {flour: 4, egg: 1})  # ceil(1000/250), ceil(4/6)

    def test_recipe_then_week_makes_one_line(self):
        flour = self.catalog('Flour', 250, 'g')
        self.sql('UPDATE catalog SET store_id=2 WHERE id=?', (flour,))
        rid = self.recipe('R', 2, [dict(name='Flour', quantity=100, unit='g', item_id=flour)])
        self.plan(day(0), 'dinner', rid, 2)
        self.assertEqual(self.api('POST', f'/api/recipes/{rid}/shop', dict(servings=2)).json, {'count': 1})
        r = self.api('POST', f'/api/meal-plans/shop?start={START}')
        self.assertEqual((r.status, r.json), (200, {'count': 1}))
        self.assertEqual([(g['item_id'], g['store_id'], g['package_size'], g['quantity'])
                          for g in self.state()['groceries']], [(flour, 2, 250, 2)])

    def test_shopping_the_week_twice_doubles_the_packages(self):
        flour = self.catalog('Flour', 250, 'g')
        rid = self.recipe('R', 2, [dict(name='Flour', quantity=300, unit='g', item_id=flour)])
        self.plan(day(0), 'dinner', rid, 2)
        for _ in range(2):
            self.api('POST', f'/api/meal-plans/shop?start={START}')
        self.assertEqual([g['quantity'] for g in self.state()['groceries']], [4])  # 2 packages each time

    def test_empty_week_adds_nothing(self):
        flour = self.catalog('Flour', 250, 'g')
        rid = self.recipe('R', 1, [dict(name='Flour', quantity=1, unit='g', item_id=flour)])
        self.plan(day(10), 'dinner', rid, 1)
        r = self.api('POST', f'/api/meal-plans/shop?start={START}')
        self.assertEqual((r.status, r.json), (200, {'count': 0}))
        self.assertEqual(self.state()['groceries'], [])

    def test_shop_needs_a_valid_start(self):
        self.assertEqual(self.api('POST', '/api/meal-plans/shop').status, 422)
        self.assertEqual(self.api('POST', '/api/meal-plans/shop?start=x').status, 422)


if __name__ == '__main__':
    unittest.main()
