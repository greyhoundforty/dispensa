import html
import http.client
import ipaddress
import json
import os
import re
import socket
import threading
import time
from collections import defaultdict, deque
from datetime import date, timedelta
from fractions import Fraction
from html.parser import HTMLParser
from math import ceil
from typing import Literal
from urllib.parse import urljoin, urlsplit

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


class ImportRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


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


FETCH_TIMEOUT = 5
MAX_REDIRECTS = 3
MAX_PAGE_BYTES = 1024 * 1024
PAGE_TYPES = {'text/html', 'application/xhtml+xml', 'application/json', 'application/ld+json'}
NO_RECIPE = 'No schema.org Recipe metadata found'


def dial(ips, port, deadline):
    """Connect to one of the already validated addresses, never to a name. Each try gets the time left."""
    error = OSError('No address to connect to')
    for ip in ips:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        try:
            return socket.create_connection((ip, port), left)
        except TimeoutError:
            raise
        except OSError as e:
            error = e
    raise error


class Abortable:
    """Lets a timer thread cut the connection at the deadline, whatever the main thread is waiting on.

    http.client times each socket read separately, so a server dripping header bytes would never trip the
    socket timeout. Shutting the socket down makes the blocked read return at once.
    """
    aborted = False
    live = None  # http.client drops self.sock once a response ends the connection, so keep our own reference

    def abort(self):
        self.aborted = True
        if self.live is not None:
            try:
                self.live.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class PageConnection(Abortable, http.client.HTTPConnection):
    def __init__(self, host, port, ips, deadline):
        super().__init__(host, port)
        self.ips, self.deadline = ips, deadline

    def connect(self):
        self.sock = self.live = dial(self.ips, self.port, self.deadline)
        if self.aborted:
            raise TimeoutError


class SecurePageConnection(Abortable, http.client.HTTPSConnection):
    def __init__(self, host, port, ips, deadline):
        super().__init__(host, port)
        self.ips, self.deadline = ips, deadline

    def connect(self):
        sock = dial(self.ips, self.port, self.deadline)
        self.sock = self.live = self._context.wrap_socket(sock, server_hostname=self.host, do_handshake_on_connect=False)
        if self.aborted:
            raise TimeoutError
        self.sock.settimeout(max(self.deadline - time.monotonic(), 0.001))
        self.sock.do_handshake()  # the timer can interrupt this, so it is covered by the deadline too


def is_public(ip):
    addr = ipaddress.ip_address(ip)
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


def resolve(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise HTTPException(502, 'Could not find that website') from None
    ips = list(dict.fromkeys(info[4][0].split('%')[0] for info in infos))
    if not ips:
        raise HTTPException(502, 'Could not find that website')
    if os.getenv('PANTRY_ALLOW_PRIVATE_URLS') != '1' and not all(is_public(ip) for ip in ips):
        raise HTTPException(422, 'That address is not allowed')
    return ips


def read_page(sock, resp, deadline):
    length = resp.getheader('Content-Length', '')
    if length.isdigit() and int(length) > MAX_PAGE_BYTES:
        raise HTTPException(422, 'That page is too large to import')
    chunks, size = [], 0
    while not resp.isclosed():  # the response closes the socket once the whole body is read
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        sock.settimeout(left)
        chunk = resp.read1(65536)
        if not chunk:
            break
        size += len(chunk)
        if size > MAX_PAGE_BYTES:
            raise HTTPException(422, 'That page is too large to import')
        chunks.append(chunk)
    return b''.join(chunks)


def fetch_page(url):
    """GET url and return (content type, text). Every hop is resolved and checked before connecting."""
    deadline = time.monotonic() + FETCH_TIMEOUT
    for _ in range(MAX_REDIRECTS + 1):
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            raise HTTPException(422, 'Enter a valid web address') from None
        if parts.scheme not in ('http', 'https') or not parts.hostname:
            raise HTTPException(422, 'Enter a web address starting with http:// or https://')
        https = parts.scheme == 'https'
        port = port or (443 if https else 80)
        ips = resolve(parts.hostname, port)  # getaddrinfo has no timeout, so a slow resolver is not cut off
        left = deadline - time.monotonic()
        if left <= 0:
            raise HTTPException(504, 'The website took too long to respond')
        conn = (SecurePageConnection if https else PageConnection)(parts.hostname, port, ips, deadline)
        timer = threading.Timer(left, conn.abort)  # one deadline for connect, headers and body
        timer.daemon = True
        timer.start()
        try:
            conn.request('GET', (parts.path or '/') + ('?' + parts.query if parts.query else ''), headers={
                'User-Agent': 'Dispensa recipe import', 'Accept': 'text/html,application/json;q=0.9',
                'Accept-Encoding': 'identity'})
            sock = conn.sock  # getresponse() drops conn.sock when the server closes the connection
            resp = conn.getresponse()
            if conn.aborted:  # a cut connection reads as the end of the headers
                raise TimeoutError
            if resp.status in (301, 302, 303, 307, 308) and resp.getheader('Location'):
                url = urljoin(url, resp.getheader('Location').strip())
                continue
            if resp.status != 200:
                raise HTTPException(502, f'The website answered with status {resp.status}')
            kind = resp.headers.get_content_type()
            if kind not in PAGE_TYPES:
                raise HTTPException(422, 'That address is not a web page or JSON document')
            body = read_page(sock, resp, deadline)
            if conn.aborted:  # the timer cut the connection, so the body may be truncated
                raise TimeoutError
            try:
                text = body.decode(resp.headers.get_content_charset() or 'utf-8', 'replace')
            except LookupError:
                text = body.decode('utf-8', 'replace')
            return kind, text
        except TimeoutError:
            raise HTTPException(504, 'The website took too long to respond') from None
        except (OSError, http.client.HTTPException):
            if conn.aborted or time.monotonic() >= deadline:
                raise HTTPException(504, 'The website took too long to respond') from None
            raise HTTPException(502, 'Could not fetch that web page') from None
        finally:
            timer.cancel()
            conn.close()
    raise HTTPException(422, 'Too many redirects')


class JsonLdParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocks, self.current = [], None

    def handle_starttag(self, tag, attrs):
        if tag == 'script' and (dict(attrs).get('type') or '').split(';')[0].strip().lower() == 'application/ld+json':
            self.current = []

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.current is not None:
            self.blocks.append(''.join(self.current))
            self.current = None


def find_recipe(documents):
    """First schema.org Recipe object in the JSON-LD documents, searching lists, @graph and nested values."""
    queue, seen = deque(documents), 0
    while queue and seen < 10000:
        node = queue.popleft()
        seen += 1
        if isinstance(node, list):
            queue.extend(node)
        elif isinstance(node, dict):
            kinds = node.get('@type')
            if any(isinstance(k, str) and re.split(r'[/:#]', k)[-1] == 'Recipe'
                   for k in (kinds if isinstance(kinds, list) else [kinds])):
                return node
            queue.extend(node.values())
    return None


def extract_recipe(kind, text):
    documents = []
    if kind.endswith('json'):
        blocks = [text]
    else:
        parser = JsonLdParser()
        try:
            parser.feed(text)
            parser.close()
        except Exception:  # hostile markup: keep whatever blocks were read
            pass
        blocks = parser.blocks
    for block in blocks:
        try:
            documents.append(json.loads(block))
        except (ValueError, RecursionError):
            continue
    recipe = find_recipe(documents)
    if recipe is None:
        raise HTTPException(422, NO_RECIPE)
    return recipe


def clean(value):
    value = re.sub(r'(?i)<br\s*/?>|</p>|</li>', '\n', str(value))
    lines = (re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]*>', ' ', line))).strip() for line in value.splitlines())
    return '\n'.join(line for line in lines if line)


def steps(node, depth=0):
    if depth > 8:
        return []
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [s for child in node for s in steps(child, depth + 1)]
    if isinstance(node, dict):
        if 'itemListElement' in node:
            return steps(node['itemListElement'], depth + 1)
        return steps(node.get('text') or node.get('name') or '', depth + 1)
    return []


def parse_servings(value):
    for part in value if isinstance(value, list) else [value]:
        found = re.search(r'\d+', str(part))
        if found:
            return min(max(int(found[0]), 1), 100000)
    return 2


VULGAR = {'½': '1/2', '⅓': '1/3', '⅔': '2/3', '¼': '1/4', '¾': '3/4', '⅕': '1/5', '⅖': '2/5', '⅗': '3/5',
          '⅘': '4/5', '⅙': '1/6', '⅚': '5/6', '⅛': '1/8', '⅜': '3/8', '⅝': '5/8', '⅞': '7/8'}
NUMBER = r'\d+\s+\d+/\d+|\d+/\d+|\d*\.\d+|\d+'
AMOUNT = re.compile(rf'({NUMBER})(?:\s*(?:-|–|to)\s*(?:{NUMBER}))?\s*')
UNITS = {unit: canonical for canonical, names in {
    'cup': 'cup cups c', 'tbsp': 'tbsp tbsps tablespoon tablespoons tbs', 'tsp': 'tsp tsps teaspoon teaspoons',
    'g': 'g gram grams', 'kg': 'kg kilogram kilograms', 'ml': 'ml milliliter milliliters millilitre millilitres',
    'l': 'l liter liters litre litres', 'oz': 'oz ounce ounces', 'lb': 'lb lbs pound pounds',
    'pinch': 'pinch pinches', 'clove': 'clove cloves', 'can': 'can cans', 'slice': 'slice slices',
    'package': 'package packages pkg'}.items() for unit in names.split()}


def parse_ingredient(line):
    text = clean(line)
    for char, fraction in VULGAR.items():
        text = re.sub(rf'(\d)\s*{char}', rf'\1 {fraction}', text).replace(char, fraction)
    quantity, unit, name = 1, 'item', text
    found = AMOUNT.match(text)
    if found:
        quantity = round(float(sum(Fraction(part) for part in found[1].split())), 4) or 1
        name = text[found.end():]
        word = re.match(r'([A-Za-z]+)\.?(?=\s|$)', name)
        if word and word[1].lower() in UNITS:
            unit, name = UNITS[word[1].lower()], name[word.end():]
        name = re.sub(r'^\s*of\s+', '', name, flags=re.I)
    name = name.strip(' ,.-')[:150]
    return dict(name=name, quantity=quantity, unit=unit, item_id=None) if name else \
        dict(name=text[:150], quantity=1, unit='item', item_id=None)


def import_recipe(url):
    url = url.strip()
    try:
        recipe = extract_recipe(*fetch_page(url))
        ingredients = recipe.get('recipeIngredient') or recipe.get('ingredients') or []
        return {
            'name': clean(recipe.get('name') or '').replace('\n', ' ')[:150],
            'servings': parse_servings(recipe.get('recipeYield') or recipe.get('yield')),
            'source_url': url,
            'instructions': clean('\n'.join(steps(recipe.get('recipeInstructions')))),
            'ingredients': [parse_ingredient(i) for i in (ingredients if isinstance(ingredients, list) else [ingredients])
                            if isinstance(i, str) and clean(i)],
        }
    except RecursionError:
        raise HTTPException(422, NO_RECIPE) from None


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

    @app.post('/api/recipes/import')
    def import_from_url(request: ImportRequest):
        return import_recipe(request.url)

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
