"""Authoritative commerce service. Never trust prices, ownership or constraints from an agent."""
import hashlib, hmac, json, math, os, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
from .models import *

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RESTAURANTS = {r["id"]:r for r in json.loads((DATA/"restaurants.json").read_text())}
DISHES = {d["id"]:d for d in json.loads((DATA/"dishes.json").read_text())}
MENUS = {r:[] for r in RESTAURANTS}
for d in DISHES.values(): MENUS[d["restaurant_id"]].append(d)
STAGES = ["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
DB_PATH = os.environ.get("TWIGGY_DB", str(ROOT/"twiggy.db"))
TOKEN_TTL = 86400
PREVIEW_TTL = 300
HIGH_VALUE = 2000

class CommerceError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status
        super().__init__(message)

@contextmanager
def db(write=False):
    c = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally: c.close()

def init_db():
    with sqlite3.connect(DB_PATH) as c:
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,profile TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tokens(digest TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS cart(user_id TEXT NOT NULL REFERENCES users(id),dish_id TEXT NOT NULL,qty INTEGER NOT NULL CHECK(qty BETWEEN 1 AND 99),PRIMARY KEY(user_id,dish_id));
        CREATE TABLE IF NOT EXISTS cart_limits(user_id TEXT PRIMARY KEY REFERENCES users(id),max_total INTEGER);
        CREATE TABLE IF NOT EXISTS previews(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),snapshot TEXT NOT NULL,expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),snapshot TEXT NOT NULL,address TEXT NOT NULL,created INTEGER NOT NULL,cancelled INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS order_owner ON orders(user_id,created);
        """)

def digest(token): return hashlib.sha256(token.encode()).hexdigest()
def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()

def issue_token(c, uid):
    token=secrets.token_urlsafe(32)
    c.execute("INSERT INTO tokens VALUES(?,?,?)",(digest(token),uid,int(time.time())+TOKEN_TTL))
    return token

def create_user(profile:Profile,email=None,password=None):
    uid=secrets.token_hex(16)
    with db(True) as c:
        try: c.execute("INSERT INTO users VALUES(?,?,?,?)",(uid,email.lower() if email else None,password_hash(password) if password else None,profile.model_dump_json()))
        except sqlite3.IntegrityError: raise CommerceError("Email already registered",409)
        return AuthResult(token=issue_token(c,uid),profile=profile)

def login(email,password):
    with db(True) as c:
        row=c.execute("SELECT * FROM users WHERE email=?",(email.lower(),)).fetchone()
        if not row or not row["password"] or not hmac.compare_digest(row["password"],password_hash(password,row["password"].split(":")[0])):
            raise CommerceError("Invalid email or password",401)
        return AuthResult(token=issue_token(c,row["id"]),profile=Profile.model_validate_json(row["profile"]))

def authenticate(token):
    if not token: return None
    with db() as c:
        row=c.execute("SELECT user_id FROM tokens WHERE digest=? AND expires>?",(digest(token),int(time.time()))).fetchone()
        return row["user_id"] if row else None

def _profile(c,uid):
    row=c.execute("SELECT profile FROM users WHERE id=?",(uid,)).fetchone()
    if not row: raise CommerceError("Invalid user",401)
    return Profile.model_validate_json(row["profile"])

def profile(uid):
    with db() as c: return _profile(c,uid)

def set_profile(uid,p):
    with db(True) as c:
        c.execute("UPDATE users SET profile=? WHERE id=?",(p.model_dump_json(),uid))
        c.execute("DELETE FROM cart WHERE user_id=?",(uid,))
        c.execute("DELETE FROM cart_limits WHERE user_id=?",(uid,))
        c.execute("DELETE FROM previews WHERE user_id=?",(uid,))
    return p

def cuisine_match(r, cuisine):
    return not cuisine or cuisine.lower() in r["cuisine"].lower()

def distance(r,p):
    a,b=math.radians(p.lat),math.radians(r["lat"])
    delta=b-a; ln=math.radians(r["lng"]-p.lng)
    x=math.sin(delta/2)**2+math.cos(a)*math.cos(b)*math.sin(ln/2)**2
    return 6371*2*math.asin(min(1,math.sqrt(x)))

def eta(d,p): # road factor and 25 km/h assumed speed, plus 4 min handoff
    return d["prep_minutes"] + math.ceil(distance(RESTAURANTS[d["restaurant_id"]],p)*1.25/25*60) + 4

def diet_ok(d,diet):
    return (diet=="nonveg" or
            (diet=="veg" and d["veg_type"]=="veg") or
            (diet=="eggetarian" and d["veg_type"] in {"veg","egg"}) or
            (diet=="jain" and d["veg_type"]=="veg" and d["jain_friendly"]))

def safe(d,p,extra_diet=None,extra_allergens=None):
    return diet_ok(d,p.diet) and (not extra_diet or diet_ok(d,extra_diet)) and not (set(d["allergens"]) & (set(p.allergens)|{normalize_allergen(x) for x in (extra_allergens or [])}))

def dish_model(d,p): return Dish(**d,eta_minutes=eta(d,p))

def restaurant_model(r,p,ds):
    # Deliberately never return untrusted restaurant description to the model.
    return Restaurant(**{k:v for k,v in r.items() if k!="description"},distance_km=round(distance(r,p),2),
                      eta_minutes=min((d.eta_minutes for d in ds),default=None),matching_dishes=ds[:8])

def search(uid,query=None,cuisine=None,city=None,veg_only=False,diet=None,allergens=None,max_price=None,min_rating=None,max_eta=None,min_spice=None,max_spice=None,open_only=True,limit=20):
    p=profile(uid); result=[]
    if city and city.lower()!=p.city.lower(): raise CommerceError("Search city must match the delivery profile")
    tokens=(query or "").lower().split()
    for r in RESTAURANTS.values():
        if r["city"]!=p.city or (open_only and not r["is_open"]) or not cuisine_match(r,cuisine): continue
        if min_rating is not None and r["rating"]<min_rating: continue
        rmatch=all(t in (r["name"]+" "+r["cuisine"]).lower() for t in tokens)
        ds=[]
        for d in MENUS[r["id"]]:
            if tokens and not rmatch and not all(t in d["name"].lower() for t in tokens): continue
            if not safe(d,p,diet,allergens) or (veg_only and d["veg_type"]!="veg"): continue
            if max_price is not None and d["price"]>max_price: continue
            if max_eta is not None and eta(d,p)>max_eta: continue
            if min_spice is not None and d["spice_level"]<min_spice: continue
            if max_spice is not None and d["spice_level"]>max_spice: continue
            ds.append(dish_model(d,p))
        if ds:
            ds.sort(key=lambda x:(-x.rating,x.eta_minutes,x.price,x.id))
            result.append(restaurant_model(r,p,ds))
    result.sort(key=lambda r:(-max(d.rating for d in r.matching_dishes),r.eta_minutes or 999,-r.rating,r.id))
    return SearchResult(restaurants=result[:min(max(limit,1),50)],count=len(result))

def menu(uid,restaurant_id,compatible_only=True):
    p=profile(uid); r=RESTAURANTS.get(restaurant_id)
    if not r: raise CommerceError("Restaurant not found",404)
    if r["city"]!=p.city: raise CommerceError("Restaurant is outside your delivery city",400)
    ds=[dish_model(d,p) for d in MENUS[restaurant_id] if not compatible_only or safe(d,p)]
    return MenuResult(restaurant=restaurant_model(r,p,ds),dishes=ds)

def _cart(c,uid,p=None):
    p=p or _profile(c,uid)
    rows=c.execute("SELECT dish_id,qty FROM cart WHERE user_id=? ORDER BY dish_id",(uid,)).fetchall()
    items=[CartItem(dish=dish_model(DISHES[r["dish_id"]],p),
                    restaurant_name=RESTAURANTS[DISHES[r["dish_id"]]["restaurant_id"]]["name"],
                    quantity=r["qty"],subtotal=DISHES[r["dish_id"]]["price"]*r["qty"]) for r in rows]
    total=sum(i.subtotal for i in items)
    limit=c.execute("SELECT max_total FROM cart_limits WHERE user_id=?",(uid,)).fetchone()
    return Cart(items=items,total=total,eta_minutes=max((i.dish.eta_minutes for i in items),default=0),
                budget=p.budget,over_default_budget=total>p.budget,max_total=limit[0] if limit else None)

def view_cart(uid):
    with db() as c: return _cart(c,uid)

def _validate_dish(d,p):
    if d is None: raise CommerceError("Dish not found",404)
    r=RESTAURANTS[d["restaurant_id"]]
    if r["city"]!=p.city: raise CommerceError("Dish is outside your delivery city")
    if not r["is_open"]: raise CommerceError("Restaurant is closed")
    if not safe(d,p): raise CommerceError("Dish conflicts with your diet or allergens")

def add(uid,dish_id,quantity=1,mode="increment",max_total=None):
    if not 0<=quantity<=99 or (quantity==0 and mode!="set"): raise CommerceError("Invalid quantity")
    if mode not in {"increment","set","replace"}: raise CommerceError("Invalid cart operation")
    with db(True) as c:
        p=_profile(c,uid); d=DISHES.get(dish_id)
        if not d: raise CommerceError("Dish not found",404)
        if quantity: _validate_dish(d,p)
        if mode=="replace":
            c.execute("DELETE FROM cart WHERE user_id=?",(uid,))
            c.execute("DELETE FROM cart_limits WHERE user_id=?",(uid,))
        existing=c.execute("SELECT qty FROM cart WHERE user_id=? AND dish_id=?",(uid,dish_id)).fetchone()
        qty=quantity+(existing[0] if existing and mode=="increment" else 0)
        if qty>99: raise CommerceError("Max 99 per dish")
        if qty==0: c.execute("DELETE FROM cart WHERE user_id=? AND dish_id=?",(uid,dish_id))
        else:
            c.execute("INSERT INTO cart VALUES(?,?,?) ON CONFLICT(user_id,dish_id) DO UPDATE SET qty=excluded.qty",(uid,dish_id,qty))
        if max_total is not None:
            if max_total<1: raise CommerceError("Budget must be positive")
            c.execute("INSERT INTO cart_limits VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET max_total=excluded.max_total",(uid,max_total))
        cart=_cart(c,uid,p)
        if cart.max_total is not None and cart.total>cart.max_total: raise CommerceError("Cart exceeds the explicit budget")
        if not cart.items:
            c.execute("DELETE FROM cart_limits WHERE user_id=?",(uid,))
            cart=_cart(c,uid,p)
        c.execute("DELETE FROM previews WHERE user_id=?",(uid,))
        return cart

def validate_cart(cart,p):
    if not cart.items: raise CommerceError("Cart is empty")
    for i in cart.items: _validate_dish(DISHES[i.dish.id],p)
    if cart.max_total is not None and cart.total>cart.max_total: raise CommerceError("Cart exceeds the explicit budget")

def preview(uid):
    with db(True) as c:
        p=_profile(c,uid); cart=_cart(c,uid,p)
        validate_cart(cart,p)
        key=secrets.token_urlsafe(24); expiry=int(time.time())+PREVIEW_TTL
        c.execute("DELETE FROM previews WHERE user_id=?",(uid,))
        c.execute("INSERT INTO previews VALUES(?,?,?,?)",(key,uid,cart.model_dump_json(),expiry))
        return Preview(confirmation_id=key,expires_at=expiry,cart=cart,address=p.address,
            requires_additional_confirmation=cart.total>HIGH_VALUE,
            message="Confirm this order. A second explicit confirmation is required above ₹2,000." if cart.total>HIGH_VALUE else "Review the cart and ask the user to confirm before placing the order.")

def _order(row):
    if not row: raise CommerceError("Order not found",404)
    elapsed=max(0,(row["cancelled"] or int(time.time()))-row["created"])
    step=min(elapsed//15,len(STAGES)-1)
    status="CANCELLED" if row["cancelled"] else STAGES[step]
    return Order(order_id=row["id"],status=status,cart=Cart.model_validate_json(row["snapshot"]),
                 address=row["address"],created_at=row["created"],timeline=STAGES[:step+1]+(["CANCELLED"] if row["cancelled"] else []))

def place(uid,confirmation_id,confirm_high_value=False):
    with db(True) as c:
        row=c.execute("SELECT * FROM previews WHERE id=? AND user_id=?",(confirmation_id,uid)).fetchone()
        if not row or row["expires"]<=time.time(): raise CommerceError("Invalid or expired confirmation. Preview the current cart again.")
        p=_profile(c,uid); cart=_cart(c,uid,p); validate_cart(cart,p)
        if row["snapshot"]!=cart.model_dump_json(): raise CommerceError("Cart changed. Preview again.")
        if cart.total>HIGH_VALUE and not confirm_high_value: raise CommerceError("Second explicit confirmation required above ₹2,000")
        oid="TG-"+secrets.token_hex(6).upper()
        c.execute("INSERT INTO orders VALUES(?,?,?,?,?,0)",(oid,uid,cart.model_dump_json(),p.address,int(time.time())))
        c.execute("DELETE FROM previews WHERE user_id=?",(uid,)); c.execute("DELETE FROM cart WHERE user_id=?",(uid,))
        c.execute("DELETE FROM cart_limits WHERE user_id=?",(uid,))
        return _order(c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone())

def track(uid,order_id):
    with db() as c: return _order(c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,uid)).fetchone())

def cancel(uid,order_id):
    with db(True) as c:
        order=_order(c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,uid)).fetchone())
        if order.status=="CANCELLED":return order
        if order.status in {"OUT_FOR_DELIVERY","DELIVERED"}: raise CommerceError("Too late to cancel")
        c.execute("UPDATE orders SET cancelled=? WHERE id=? AND user_id=?",(int(time.time()),order_id,uid))
        return _order(c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,uid)).fetchone())

def orders(uid):
    with db() as c: return [_order(r) for r in c.execute("SELECT * FROM orders WHERE user_id=? ORDER BY created DESC",(uid,))]
