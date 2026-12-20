import recipes
import os, sqlite3, secrets, hashlib, hmac
from datetime import date, timedelta
from contextlib import contextmanager
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pathlib import Path
app=FastAPI(title='Dispensa')
DB=os.getenv('PANTRY_DB','data/pantry.db')
Path(DB).parent.mkdir(parents=True,exist_ok=True)
PASSWORD=os.getenv('PANTRY_PASSWORD','')
@contextmanager
def db():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON')
 try:
  with c: yield c
 finally: c.close()
with db() as c:
 c.executescript('''CREATE TABLE IF NOT EXISTS stores(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,cadence INTEGER NOT NULL,next_trip TEXT NOT NULL,aisles TEXT NOT NULL); CREATE TABLE IF NOT EXISTS catalog(id INTEGER PRIMARY KEY,name TEXT COLLATE NOCASE UNIQUE NOT NULL,category TEXT NOT NULL,store_id INTEGER REFERENCES stores(id),package_size REAL NOT NULL DEFAULT 1,unit TEXT NOT NULL DEFAULT 'item'); CREATE TABLE IF NOT EXISTS catalog_store_sizes(item_id INTEGER NOT NULL REFERENCES catalog(id) ON DELETE CASCADE,store_id INTEGER NOT NULL REFERENCES stores(id) ON DELETE CASCADE,package_size REAL NOT NULL,PRIMARY KEY(item_id,store_id)); CREATE TABLE IF NOT EXISTS groceries(id INTEGER PRIMARY KEY,item_id INTEGER NOT NULL REFERENCES catalog(id),store_id INTEGER REFERENCES stores(id),quantity REAL NOT NULL,done INTEGER DEFAULT 0,package_size REAL NOT NULL,unit TEXT NOT NULL); CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,item_id INTEGER REFERENCES catalog(id),store_id INTEGER REFERENCES stores(id),quantity REAL,package_size REAL,unit TEXT,purchased_at TEXT); CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY);''')
 for n,d in [('Harris Teeter',7),('Walmart',14),('Sam’s Club',30)]: c.execute('INSERT OR IGNORE INTO stores(name,cadence,next_trip,aisles) VALUES(?,?,?,?)',(n,d,str(date.today()),'Produce,Deli & bakery,Meat & seafood,Pantry,Dairy & eggs,Frozen,Household,Other'))
@app.middleware('http')
async def auth(req:Request,call_next):
 if req.url.path.startswith('/api/') and req.url.path!='/api/login':
  with db() as c: valid=c.execute('SELECT 1 FROM sessions WHERE token=?',(req.cookies.get('pantry_session',''),)).fetchone()
  if not PASSWORD or not valid:
   from fastapi.responses import JSONResponse
   return JSONResponse({'detail':'Set PANTRY_PASSWORD and sign in'},status_code=401)
 return await call_next(req)
class Login(BaseModel): password:str
@app.post('/api/login')
def login(v:Login,response:Response):
 if not PASSWORD or not hmac.compare_digest(v.password,PASSWORD): raise HTTPException(401,'Invalid password or server not configured')
 token=secrets.token_urlsafe(32)
 with db() as c: c.execute('INSERT INTO sessions VALUES(?)',(token,))
 response.set_cookie('pantry_session',token,httponly=True,samesite='strict',secure=os.getenv('PANTRY_SECURE_COOKIE')=='1'); return {'ok':True}
@app.post('/api/logout')
def logout(request:Request,response:Response):
 with db() as c: c.execute('DELETE FROM sessions WHERE token=?',(request.cookies.get('pantry_session',''),))
 response.delete_cookie('pantry_session'); return {'ok':True}
@app.get('/api/state')
def state():
 with db() as c:
  s={'recipes':recipes.library(c)} | {k:[dict(r) for r in c.execute(q)] for k,q in {'stores':'SELECT * FROM stores','catalog':'SELECT * FROM catalog ORDER BY name','groceries':'SELECT g.*,i.name,i.category FROM groceries g JOIN catalog i ON i.id=g.item_id ORDER BY g.id','history':'SELECT h.*,i.name,s.name AS store FROM history h JOIN catalog i ON i.id=h.item_id LEFT JOIN stores s ON s.id=h.store_id ORDER BY h.id DESC LIMIT 200'}.items()}
  by_id={i['id']:i|{'store_sizes':[]} for i in s['catalog']}
  for r in c.execute('SELECT item_id,store_id,package_size FROM catalog_store_sizes ORDER BY store_id'): by_id[r['item_id']]['store_sizes'].append({'store_id':r['store_id'],'package_size':r['package_size']})
  s['catalog']=[by_id[i['id']] for i in s['catalog']]
  return s
class Item(BaseModel):
 name:str=Field(min_length=1,max_length=150); category:str='Other'; store_id:int|None=None; quantity:float=Field(gt=0); package_size:float=Field(gt=0); unit:str='item'
@app.post('/api/items')
def add(v:Item):
 with db() as c:
  c.execute('INSERT INTO catalog(name,category,store_id,package_size,unit) VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET category=excluded.category,store_id=excluded.store_id,package_size=excluded.package_size,unit=excluded.unit',(v.name.strip(),v.category,v.store_id,v.package_size,v.unit))
  i=c.execute('SELECT id FROM catalog WHERE name=?',(v.name.strip(),)).fetchone()[0]
  c.execute('INSERT INTO groceries(item_id,store_id,quantity,package_size,unit) VALUES(?,?,?,?,?)',(i,v.store_id,v.quantity,v.package_size,v.unit))
 return {'ok':True}
class StoreSize(BaseModel): package_size:float=Field(gt=0,allow_inf_nan=False)
def known(c,item_id,store_id):
 if not c.execute('SELECT 1 FROM catalog WHERE id=?',(item_id,)).fetchone(): raise HTTPException(404,'Item not found')
 if not c.execute('SELECT 1 FROM stores WHERE id=?',(store_id,)).fetchone(): raise HTTPException(404,'Store not found')
@app.put('/api/catalog/{item_id}/store-sizes/{store_id}')
def set_store_size(item_id:int,store_id:int,v:StoreSize):
 with db() as c:
  known(c,item_id,store_id)
  c.execute('INSERT INTO catalog_store_sizes(item_id,store_id,package_size) VALUES(?,?,?) ON CONFLICT(item_id,store_id) DO UPDATE SET package_size=excluded.package_size',(item_id,store_id,v.package_size))
 return {'ok':True}
@app.delete('/api/catalog/{item_id}/store-sizes/{store_id}')
def clear_store_size(item_id:int,store_id:int):
 with db() as c:
  known(c,item_id,store_id)
  c.execute('DELETE FROM catalog_store_sizes WHERE item_id=? AND store_id=?',(item_id,store_id))
 return {'ok':True}
class Edit(BaseModel): store_id:int|None=None; quantity:float=Field(gt=0); done:bool=False; package_size:float=Field(gt=0); unit:str='item'
@app.put('/api/items/{id}')
def edit(id:int,v:Edit):
 with db() as c: c.execute('UPDATE groceries SET store_id=?,quantity=?,done=?,package_size=?,unit=? WHERE id=?',(v.store_id,v.quantity,v.done,v.package_size,v.unit,id))
 return {'ok':True}
@app.delete('/api/items/{id}')
def delete(id:int):
 with db() as c: c.execute('DELETE FROM groceries WHERE id=?',(id,))
 return {'ok':True}
class Store(BaseModel): name:str=Field(min_length=1); cadence:int=Field(ge=1,le=365); next_trip:date; aisles:str
@app.post('/api/stores')
def add_store(v:Store):
 with db() as c: c.execute('INSERT INTO stores(name,cadence,next_trip,aisles) VALUES(?,?,?,?)',(v.name,v.cadence,str(v.next_trip),v.aisles))
 return {'ok':True}
@app.put('/api/stores/{id}')
def edit_store(id:int,v:Store):
 with db() as c: c.execute('UPDATE stores SET name=?,cadence=?,next_trip=?,aisles=? WHERE id=?',(v.name,v.cadence,str(v.next_trip),v.aisles,id))
 return {'ok':True}
@app.post('/api/checkout/{id}')
def checkout(id:int):
 with db() as c:
  rows=c.execute('SELECT * FROM groceries WHERE done=1 AND store_id IS ?',(id or None,)).fetchall()
  for r in rows:
   c.execute('INSERT INTO history(item_id,store_id,quantity,package_size,unit,purchased_at) VALUES(?,?,?,?,?,?)',(r['item_id'],r['store_id'],r['quantity'],r['package_size'],r['unit'],str(date.today())))
   c.execute('DELETE FROM groceries WHERE id=?',(r['id'],))
  if rows and id: c.execute('UPDATE stores SET next_trip=date(?,\'+\'||cadence||\' days\') WHERE id=?',(str(date.today()),id))
 return {'count':len(rows)}
recipes.register(app, db)
app.mount('/',StaticFiles(directory=Path(__file__).parent/'static',html=True),name='static')
