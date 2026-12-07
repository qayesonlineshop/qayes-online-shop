import os, sqlite3, uuid
from pathlib import Path
from flask import Flask, jsonify, request, render_template_string
from werkzeug.utils import secure_filename

app = Flask(__name__)
ROOT = Path(__file__).resolve().parent
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", str(ROOT / "static" / "uploads")))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
DB = os.environ.get("DATABASE_PATH", str(ROOT / "qayes.db"))
ADMIN_KEY = os.environ.get("ADMIN_KEY", "change-me")
ALLOWED = {"jpg", "jpeg", "png", "webp", "gif"}

def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c

def init():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS products(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            category TEXT DEFAULT '', description TEXT DEFAULT '',
            price_bdt REAL NOT NULL DEFAULT 0, stock INTEGER NOT NULL DEFAULT 0,
            image_url TEXT DEFAULT '', active INTEGER DEFAULT 1)""")
        c.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
        defaults = {
            "shop_name": "Qayes Online Shop", "delivery_charge_bdt": "60",
            "card_enabled": "1", "bkash_enabled": "1",
            "nagad_enabled": "1", "cod_enabled": "1"
        }
        for k, v in defaults.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))

def settings():
    with db() as c:
        return {r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings")}

def save_image(f):
    if not f or not f.filename:
        return ""
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext not in ALLOWED:
        raise ValueError("ছবি JPG, PNG, WEBP অথবা GIF হতে হবে।")
    name = secure_filename(Path(f.filename).stem)[:35] or "product"
    filename = f"{name}-{uuid.uuid4().hex[:10]}.{ext}"
    f.save(UPLOAD_DIR / filename)
    return "/static/uploads/" + filename

def authorized():
    return ADMIN_KEY != "change-me" and request.headers.get("X-Admin-Key", "") == ADMIN_KEY

def admin_key_valid(key):
    return ADMIN_KEY != "change-me" and key == ADMIN_KEY

@app.get("/")
def home():
    s = settings()
    return render_template_string(STORE_HTML, s=s)

@app.get("/health")
def health():
    return jsonify(status="ok")

@app.get("/api/v1/products")
def products():
    with db() as c:
        rows = c.execute("SELECT * FROM products WHERE active=1 ORDER BY id DESC").fetchall()
    return jsonify(items=[dict(r) for r in rows])

@app.get("/api/v1/settings")
def public_settings():
    s = settings()
    return jsonify({k: s.get(k) for k in (
        "shop_name", "delivery_charge_bdt", "card_enabled",
        "bkash_enabled", "nagad_enabled", "cod_enabled"
    )})

@app.post("/api/v1/admin/products")
def api_add_product():
    if not authorized():
        return jsonify(error="Unauthorized"), 401
    d = request.form if request.form else (request.get_json(silent=True) or {})
    try:
        image_url = str(d.get("image_url", "")).strip()
        if request.files.get("image"):
            image_url = save_image(request.files["image"])
        name = str(d.get("name", "")).strip()
        if not name:
            return jsonify(error="Product name is required"), 400
        with db() as c:
            cur = c.execute(
                "INSERT INTO products(name,category,description,price_bdt,stock,image_url) VALUES(?,?,?,?,?,?)",
                (name, d.get("category", ""), d.get("description", ""),
                 float(d.get("price_bdt", 0)), int(d.get("stock", 0)), image_url)
            )
        return jsonify(ok=True, id=cur.lastrowid, image_url=image_url), 201
    except ValueError as e:
        return jsonify(error=str(e)), 400

@app.put("/api/v1/admin/products/<int:pid>")
def edit_product(pid):
    if not authorized():
        return jsonify(error="Unauthorized"), 401
    d = request.get_json(silent=True) or {}
    fields = [k for k in ("name", "category", "description", "price_bdt",
                           "stock", "image_url", "active") if k in d]
    if fields:
        with db() as c:
            c.execute("UPDATE products SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?",
                      [d[k] for k in fields] + [pid])
    return jsonify(ok=True)

@app.delete("/api/v1/admin/products/<int:pid>")
def delete_product(pid):
    if not authorized():
        return jsonify(error="Unauthorized"), 401
    with db() as c:
        c.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
    return jsonify(ok=True)

@app.route("/admin", methods=["GET", "POST"])
def admin():
    msg = ""
    if request.method == "POST":
        key = request.form.get("admin_key", "")
        action = request.form.get("action", "")
        if not admin_key_valid(key):
            msg = "Admin Key ভুল অথবা Render-এ ADMIN_KEY সেট করা নেই।"
        elif action == "settings":
            values = {
                "shop_name": request.form.get("shop_name", "Qayes Online Shop"),
                "delivery_charge_bdt": request.form.get("delivery_charge_bdt", "60"),
                "card_enabled": "1" if request.form.get("card_enabled") else "0",
                "bkash_enabled": "1" if request.form.get("bkash_enabled") else "0",
                "nagad_enabled": "1" if request.form.get("nagad_enabled") else "0",
                "cod_enabled": "1" if request.form.get("cod_enabled") else "0"
            }
            with db() as c:
                for k, v in values.items():
                    c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, v))
            msg = "Shop Settings সংরক্ষণ হয়েছে।"
        elif action == "add":
            try:
                image_url = request.form.get("image_url", "").strip()
                if request.files.get("image"):
                    image_url = save_image(request.files["image"])
                name = request.form.get("name", "").strip()
                if not name:
                    raise ValueError("পণ্যের নাম দিন।")
                with db() as c:
                    c.execute(
                        "INSERT INTO products(name,category,description,price_bdt,stock,image_url) VALUES(?,?,?,?,?,?)",
                        (name, request.form.get("category", ""),
                         request.form.get("description", ""),
                         float(request.form.get("price_bdt", 0)),
                         int(request.form.get("stock", 0)), image_url)
                    )
                msg = "পণ্য যোগ হয়েছে।"
            except ValueError as e:
                msg = str(e)

    s = settings()
    with db() as c:
        rows = c.execute("SELECT * FROM products WHERE active=1 ORDER BY id DESC").fetchall()
    return render_template_string(ADMIN_HTML, msg=msg, s=s, rows=rows)

STORE_HTML = r"""
<!doctype html>
<html lang="bn">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0756b8">
<title>{{ s.get('shop_name','Qayes Online Shop') }}</title>
<style>
:root{--blue:#0756b8;--deep:#063b83;--orange:#ff8a00;--ink:#172033;--muted:#687386;--line:#e8edf4;--bg:#f6f8fc}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:Arial,"Noto Sans Bengali",sans-serif}
.topbar{background:#fff;border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
.nav{max-width:1180px;margin:auto;padding:12px 20px;display:flex;align-items:center;gap:16px}
.logo{width:64px;height:64px;object-fit:contain}.brand{font-weight:800;font-size:20px;color:var(--deep);line-height:1.2}
.brand small{display:block;font-size:11px;color:var(--muted);font-weight:600;letter-spacing:2px;margin-top:4px}
.navright{margin-left:auto;color:var(--muted);font-size:13px}
.hero{max-width:1180px;margin:24px auto 18px;padding:0 20px}
.hero-inner{background:linear-gradient(115deg,#063b83,#0874db);color:white;border-radius:22px;padding:34px 36px;position:relative;overflow:hidden}
.hero-inner:after{content:"";position:absolute;width:260px;height:260px;border:35px solid #ffffff18;border-radius:50%;right:7%;top:-90px}
.hero h1{font-size:clamp(25px,4vw,42px);margin:0 0 10px;max-width:650px}
.hero p{margin:0;color:#e4efff;font-size:15px;line-height:1.7;max-width:560px}
.hero-tag{display:inline-block;margin-top:20px;background:var(--orange);color:#241300;padding:9px 16px;border-radius:30px;font-weight:800;font-size:13px}
.main{max-width:1180px;margin:0 auto;padding:0 20px 50px}
.section-head{display:flex;align-items:end;justify-content:space-between;gap:12px;margin:25px 0 16px}
.section-head h2{margin:0;font-size:24px}.section-head p{margin:5px 0 0;color:var(--muted);font-size:13px}
.search{width:min(330px,100%);padding:12px 15px;border:1px solid var(--line);border-radius:12px;background:white;font-size:14px;outline-color:var(--blue)}
.products{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:18px}
.card{background:white;border:1px solid var(--line);border-radius:17px;overflow:hidden;box-shadow:0 5px 18px #10264a08;transition:.2s}
.card:hover{transform:translateY(-3px);box-shadow:0 12px 28px #10264a12}
.photo{height:205px;background:#f0f3f8;display:flex;align-items:center;justify-content:center}
.photo img{width:100%;height:100%;object-fit:contain}
.no-photo{font-size:42px;color:#9aa8bc}.info{padding:15px}
.category{font-size:11px;color:var(--blue);font-weight:700;text-transform:uppercase;letter-spacing:.7px}
.name{font-size:16px;font-weight:700;margin:7px 0;min-height:38px}
.desc{font-size:12px;line-height:1.55;color:var(--muted);min-height:36px}
.price-row{display:flex;justify-content:space-between;align-items:center;margin-top:14px;gap:8px}
.price{font-size:18px;color:var(--deep);font-weight:800}.stock{font-size:11px;color:#18834b;background:#eaf8f0;padding:5px 8px;border-radius:20px}
.stock.out{color:#a33;background:#fff0f0}
.empty{grid-column:1/-1;text-align:center;background:white;padding:40px;border-radius:16px;color:var(--muted)}
.footer{text-align:center;padding:25px 15px;color:#7a8494;font-size:12px;border-top:1px solid var(--line);background:white}
@media(max-width:900px){.products{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:620px){.nav{padding:9px 14px}.logo{width:52px;height:52px}.brand{font-size:17px}.navright{font-size:11px}.hero{margin:14px auto}.hero-inner{padding:25px 22px;border-radius:17px}.main{padding:0 14px 35px}.section-head{align-items:stretch;flex-direction:column}.search{width:100%}.products{grid-template-columns:repeat(2,minmax(0,1fr));gap:11px}.photo{height:155px}.info{padding:11px}.name{font-size:14px;min-height:34px}.desc{font-size:11px}.price{font-size:15px}}
@media(max-width:360px){.products{grid-template-columns:1fr}.photo{height:210px}}
</style>
</head>
<body>
<header class="topbar"><div class="nav">
<img class="logo" src="/static/qayes-logo.png" alt="Qayes Online Shop logo">
<div class="brand">{{ s.get('shop_name','Qayes Online Shop') }}<small>ONLINE SHOP</small></div>
<div class="navright">Welcome to our store</div>
</div></header>
<section class="hero"><div class="hero-inner">
<h1>আপনার পছন্দের পণ্য, এখন এক জায়গায়</h1>
<p>Qayes Online Shop-এ স্বাগতম। আমাদের পণ্যের কালেকশন দেখুন এবং আপনার পছন্দের পণ্য খুঁজে নিন।</p>
<span class="hero-tag">বিশ্বস্ত অনলাইন শপিং</span>
</div></section>
<main class="main">
<div class="section-head"><div><h2>আমাদের পণ্য</h2><p>নতুন ও জনপ্রিয় পণ্যের কালেকশন</p></div>
<input id="search" class="search" type="search" placeholder="পণ্যের নাম বা ক্যাটাগরি খুঁজুন..."></div>
<div id="products" class="products"><div class="empty">পণ্য লোড হচ্ছে...</div></div>
</main>
<footer class="footer">© <span id="year"></span> {{ s.get('shop_name','Qayes Online Shop') }} · All rights reserved</footer>
<script>
document.getElementById('year').textContent=new Date().getFullYear();
let allProducts=[];
const target=document.getElementById('products');
function safeText(value){return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function render(items){
 if(!items.length){target.innerHTML='<div class="empty">এখনো কোনো পণ্য যোগ করা হয়নি।</div>';return;}
 target.innerHTML=items.map(p=>`<article class="card"><div class="photo">${p.image_url?`<img src="${safeText(p.image_url)}" alt="${safeText(p.name)}" loading="lazy">`:'<span class="no-photo">🛍️</span>'}</div><div class="info"><div class="category">${safeText(p.category||'PRODUCT')}</div><div class="name">${safeText(p.name)}</div><div class="desc">${safeText(p.description||'')}</div><div class="price-row"><span class="price">৳${Number(p.price_bdt||0).toLocaleString('en-BD')}</span><span class="stock ${Number(p.stock)<=0?'out':''}">${Number(p.stock)>0?'স্টক আছে':'স্টক শেষ'}</span></div></div></article>`).join('');
}
fetch('/api/v1/products').then(r=>r.json()).then(data=>{allProducts=data.items||[];render(allProducts)}).catch(()=>{target.innerHTML='<div class="empty">পণ্য লোড করা যাচ্ছে না। কিছুক্ষণ পর আবার চেষ্টা করুন।</div>';});
document.getElementById('search').addEventListener('input',e=>{const q=e.target.value.trim().toLowerCase();render(allProducts.filter(p=>(p.name+' '+p.category+' '+p.description).toLowerCase().includes(q)));});
</script>
</body></html>
"""

ADMIN_HTML = r"""
<!doctype html><html lang="bn"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Qayes Online Shop — Admin</title>
<style>
:root{--blue:#0756b8;--deep:#063b83;--orange:#ff8a00;--bg:#f4f7fc;--line:#e5ebf4}
*{box-sizing:border-box}body{font-family:Arial,"Noto Sans Bengali",sans-serif;background:var(--bg);margin:0;padding:20px;color:#182235}
header{max-width:920px;margin:0 auto 18px;display:flex;align-items:center;gap:13px}
header img{width:58px;height:58px;object-fit:contain;background:white;border-radius:13px}
h1{font-size:21px;color:var(--deep);margin:0}header p{margin:4px 0 0;color:#718096;font-size:12px}
.wrap{max-width:920px;margin:auto}.box{background:white;padding:20px;border:1px solid var(--line);border-radius:16px;margin:14px 0;box-shadow:0 5px 20px #0c2d5908}
h2{font-size:18px;margin:0 0 15px;color:var(--deep)}
label{display:block;margin:11px 0 6px;font-size:13px;font-weight:700;color:#39465a}
input,textarea{box-sizing:border-box;width:100%;padding:12px;border:1px solid #d7dfeb;border-radius:9px;background:#fff;font:inherit;outline-color:var(--blue)}
button{background:var(--orange);color:#281500;border:0;padding:12px 18px;border-radius:9px;margin-top:14px;font-weight:800;cursor:pointer}
button:hover{filter:brightness(.96)}.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.checks{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin-top:12px}
.check{display:flex;align-items:center;gap:8px;background:#f7f9fd;padding:10px;border-radius:9px;margin:0}.check input{width:auto}
.msg{background:#eaf8f0;color:#17643b;padding:12px;border-radius:9px}.hint{font-size:12px;color:#718096}
.item{border-top:1px solid var(--line);padding:13px 0;display:flex;align-items:center;gap:13px}
.item img{width:76px;height:76px;object-fit:contain;background:#f4f6fa;border-radius:9px}
@media(max-width:560px){body{padding:13px}.box{padding:15px}.grid{grid-template-columns:1fr}.checks{grid-template-columns:1fr}header img{width:50px;height:50px}}
</style></head><body>
<header><img src="/static/qayes-logo.png" alt="Qayes logo"><div><h1>Qayes Online Shop</h1><p>SHOP ADMINISTRATION</p></div></header>
<div class="wrap">
{% if msg %}<p class="msg">{{msg}}</p>{% endif %}
<div class="box"><form method="post">
<h2>Shop Settings</h2><label>Admin Key</label><input type="password" name="admin_key" required autocomplete="current-password">
<label>Shop Name</label><input name="shop_name" value="{{s.get('shop_name','Qayes Online Shop')}}">
<label>Delivery Charge (BDT)</label><input name="delivery_charge_bdt" type="number" min="0" value="{{s.get('delivery_charge_bdt','60')}}">
<div class="checks">
<label class="check"><input type="checkbox" name="card_enabled" {% if s.get('card_enabled','1')=='1' %}checked{% endif %}> Card</label>
<label class="check"><input type="checkbox" name="bkash_enabled" {% if s.get('bkash_enabled','1')=='1' %}checked{% endif %}> bKash</label>
<label class="check"><input type="checkbox" name="nagad_enabled" {% if s.get('nagad_enabled','1')=='1' %}checked{% endif %}> Nagad</label>
<label class="check"><input type="checkbox" name="cod_enabled" {% if s.get('cod_enabled','1')=='1' %}checked{% endif %}> Cash on Delivery</label>
</div><button name="action" value="settings">Save Settings</button></form></div>
<div class="box"><form method="post" enctype="multipart/form-data">
<h2>নতুন পণ্য যোগ করুন</h2><label>Admin Key</label><input type="password" name="admin_key" required autocomplete="current-password">
<label>Product Name</label><input name="name" required><label>Category</label><input name="category">
<label>Description</label><textarea name="description" rows="3"></textarea>
<div class="grid"><div><label>Price (BDT)</label><input name="price_bdt" type="number" min="0" step="0.01" required></div>
<div><label>Stock</label><input name="stock" type="number" min="0" value="0" required></div></div>
<label>মোবাইল গ্যালারি থেকে পণ্যের ছবি বাছুন</label><input type="file" name="image" accept="image/png,image/jpeg,image/webp,image/gif">
<p class="hint">সর্বোচ্চ 5 MB · JPG, PNG, WEBP বা GIF</p>
<label>অথবা Image URL</label><input name="image_url" placeholder="https://...">
<button name="action" value="add">Add Product</button></form></div>
<div class="box"><h2>Products ({{rows|length}})</h2>
{% for p in rows %}<div class="item">{% if p['image_url'] %}<img src="{{p['image_url']}}" alt="product">{% endif %}
<div><strong>{{p['name']}}</strong><br><span class="hint">৳{{p['price_bdt']}} · Stock: {{p['stock']}}</span></div></div>
{% else %}<p class="hint">No products yet</p>{% endfor %}</div>
</div></body></html>
"""

init()
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))
