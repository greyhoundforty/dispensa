import json
from collections import defaultdict
from datetime import date, timedelta
from fractions import Fraction
from math import ceil
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, PositiveInt


class Ingredient(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=150)
    quantity: float = Field(gt=0)
    unit: str = Field(min_length=1)
    item_id: PositiveInt | None = None


class Portions(BaseModel):
    servings: PositiveInt = Field(le=100000)


class Recipe(Portions):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    instructions: str = ''
    source_url: HttpUrl | None = None
    ingredients: list[Ingredient] = Field(min_length=1)


class Meal(Portions):
    recipe_id: PositiveInt


Slot = Literal['breakfast', 'lunch', 'dinner']


def library(c):
    return [dict(row, ingredients=json.loads(row['ingredients']))
            for row in c.execute('SELECT * FROM recipes ORDER BY name COLLATE NOCASE')]


def require_recipe(c, recipe_id):
    row = c.execute('SELECT * FROM recipes WHERE id=?', (recipe_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'Recipe not found')
    return row


def save(c, recipe, recipe_id=None):
    if recipe_id is not None:
        require_recipe(c, recipe_id)
    for ing in recipe.ingredients:
        if ing.item_id is None:
            c.execute("""INSERT INTO catalog(name, category, unit) VALUES (?, 'Other', ?)
                         ON CONFLICT(name) DO NOTHING""", (ing.name, ing.unit))
            ing.item_id = c.execute('SELECT id FROM catalog WHERE name=?', (ing.name,)).fetchone()[0]
        catalog_item(c, ing)
    values = (recipe.name, recipe.servings, recipe.instructions,
              str(recipe.source_url) if recipe.source_url else None,
              json.dumps([i.model_dump() for i in recipe.ingredients]))
    if recipe_id is None:
        recipe_id = c.execute("""INSERT INTO recipes(name, servings, instructions, source_url, ingredients)
                                 VALUES (?,?,?,?,?)""", values).lastrowid
    else:
        c.execute("""UPDATE recipes SET name=?, servings=?, instructions=?, source_url=?, ingredients=?
                     WHERE id=?""", (*values, recipe_id))
    return {'id': recipe_id}


def catalog_item(c, ing):
    item = c.execute('SELECT * FROM catalog WHERE id=?', (ing.item_id,)).fetchone()
    if not item:
        raise HTTPException(422, 'Unknown catalog item')
    if item['unit'].strip().casefold() != ing.unit.casefold():
        raise HTTPException(409, f"Use {item['unit']} for {item['name']}. Unit conversion is unavailable.")
    return item


def shop(c, meals):
    totals = defaultdict(Fraction)
    items = {}
    for row, servings in meals:
        scale = Fraction(servings, row['servings'])
        for raw in json.loads(row['ingredients']):
            ing = Ingredient(**raw)
            items[ing.item_id] = catalog_item(c, ing)
            totals[ing.item_id] += Fraction(str(ing.quantity)) * scale
    for key, amount in totals.items():
        item = items[key]
        size = item['package_size']
        if item['store_id'] is not None:
            override = c.execute('SELECT package_size FROM catalog_store_sizes WHERE item_id=? AND store_id=?',
                                 (key, item['store_id'])).fetchone()
            if override:
                size = override['package_size']
        packages = ceil(amount / Fraction(str(size)))
        line = (key, item['store_id'], size, item['unit'])
        # Add to the oldest open line for this item, store, package and unit, in one statement.
        merged = c.execute("""UPDATE groceries SET quantity = quantity + ?
                              WHERE id = (SELECT min(id) FROM groceries
                                          WHERE done = 0 AND item_id = ? AND store_id IS ?
                                          AND package_size = ? AND unit = ?)""",
                           (packages, *line)).rowcount
        if not merged:
            c.execute("""INSERT INTO groceries(item_id, store_id, package_size, unit, quantity)
                         VALUES (?,?,?,?,?)""", (*line, packages))
    return {'count': len(totals)}


def register(app, db):
    with db() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS recipes(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, servings INTEGER NOT NULL,
                instructions TEXT NOT NULL, source_url TEXT, ingredients TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meal_plans(
                day TEXT NOT NULL, slot TEXT NOT NULL,
                recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
                servings INTEGER NOT NULL, PRIMARY KEY(day, slot)
            );
        """)

    @app.get('/api/recipes')
    def recipes():
        with db() as c:
            return library(c)

    @app.post('/api/recipes')
    def create(recipe: Recipe):
        with db() as c:
            return save(c, recipe)

    @app.put('/api/recipes/{recipe_id}')
    def update(recipe_id: int, recipe: Recipe):
        with db() as c:
            return save(c, recipe, recipe_id)

    @app.delete('/api/recipes/{recipe_id}')
    def delete(recipe_id: int):
        with db() as c:
            require_recipe(c, recipe_id)
            c.execute('DELETE FROM recipes WHERE id=?', (recipe_id,))
            return {'ok': True}

    @app.post('/api/recipes/{recipe_id}/shop')
    def shop_recipe(recipe_id: int, portions: Portions):
        with db() as c:
            return shop(c, [(require_recipe(c, recipe_id), portions.servings)])

    @app.get('/api/meal-plans')
    def plans(start: date):
        with db() as c:
            return [dict(r) for r in c.execute(
                'SELECT * FROM meal_plans WHERE day BETWEEN ? AND ? ORDER BY day',
                (str(start), str(start + timedelta(days=6))))]

    @app.put('/api/meal-plans/{day}/{slot}')
    def plan(day: date, slot: Slot, meal: Meal):
        with db() as c:
            require_recipe(c, meal.recipe_id)
            c.execute("""INSERT INTO meal_plans(day, slot, recipe_id, servings) VALUES (?,?,?,?)
                         ON CONFLICT(day, slot) DO UPDATE SET
                         recipe_id=excluded.recipe_id, servings=excluded.servings""",
                      (str(day), slot, meal.recipe_id, meal.servings))
            return {'ok': True}

    @app.delete('/api/meal-plans/{day}/{slot}')
    def clear(day: date, slot: Slot):
        with db() as c:
            c.execute('DELETE FROM meal_plans WHERE day=? AND slot=?', (str(day), slot))
            return {'ok': True}

    @app.post('/api/meal-plans/shop')
    def shop_week(start: date):
        with db() as c:
            rows = c.execute("""SELECT r.*, m.servings AS portions FROM meal_plans m
                                JOIN recipes r ON r.id=m.recipe_id WHERE m.day BETWEEN ? AND ?""",
                             (str(start), str(start + timedelta(days=6))))
            return shop(c, ((r, r['portions']) for r in rows))
