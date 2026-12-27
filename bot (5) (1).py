import os, json, time, html, sqlite3, threading, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

TOKEN = os.environ["BOT_TOKEN"]
ADMINS = [int(x) for x in (os.getenv("ADMIN_IDS") or os.environ["ADMIN_ID"]).split(",")]
ADMIN = ADMINS[0]  # hozir ishlayotgan admin
db = sqlite3.connect(os.getenv("DB_PATH", "bot.db"), isolation_level=None)
db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT, balance INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, cat TEXT, name TEXT, price INTEGER, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, uid INTEGER, name TEXT, target TEXT, price INTEGER, status TEXT DEFAULT 'new');
CREATE TABLE IF NOT EXISTS pays(id INTEGER PRIMARY KEY, uid INTEGER, amount INTEGER, status TEXT DEFAULT 'new');
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS channels(chat TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS promos(code TEXT PRIMARY KEY, amount INTEGER, uses INTEGER);
CREATE TABLE IF NOT EXISTS used(code TEXT, uid INTEGER, PRIMARY KEY(code, uid));
""")
q = lambda sql, *a: db.execute(sql, a).fetchall()
if "icon" not in [c[1] for c in q("PRAGMA table_info(items)")]:
    q("ALTER TABLE items ADD COLUMN icon TEXT")
def one(sql, *a):
    r = q(sql, *a)
    return r[0] if r else None

if not one("SELECT 1 FROM items"):
    start = [("stars", f"{n} Stars", n * 200) for n in (50, 100, 150, 200)]
    start += [("gift", "🧸 Bear", 3000), ("gift", "💝 Yurakcha", 3000), ("premium", "1 oylik", 45000)]
    start += [("premium", f"{m} oylik", 0) for m in (3, 6, 12)]  # 0 = narx hali qo'yilmagan
    db.executemany("INSERT INTO items(cat,name,price) VALUES(?,?,?)", start)

AMOUNTS = (50, 75, 100, 150, 200, 250, 300, 500, 1000, 2000, 3000)
MORE = (400, 600, 700, 800, 1500, 2500, 5000, 10000)  # "Yoyish" tugmasi
for n in AMOUNTS:
    if not one("SELECT 1 FROM items WHERE cat='stars' AND name=?", f"{n} Stars"):
        q("INSERT INTO items(cat,name,price) VALUES('stars',?,?)", f"{n} Stars", n * 200)

def rate():
    r = one("SELECT v FROM settings WHERE k='rate'")
    return int(r[0]) if r else 200

def product(i):  # manfiy i = qo‘lda kiritilgan Stars soni
    if i < 0: return (f"{-i} Stars", -i * rate(), "stars")
    return one("SELECT name,price,cat FROM items WHERE id=? AND active=1", i)

def ask_target(uid, i):
    r = product(i)
    if not r or not r[1]: return send(uid, "Bu mahsulot hozircha sotuvda emas")
    state[uid] = ("target", i)
    send(uid, f"{esc(r[0])} — {fmt(r[1])} so‘m\n\nKimga yuborilsin? @username yozing:")

def stars_screen(uid, expand=False):
    found = {}
    for i, name, icon in q("SELECT id,name,icon FROM items WHERE cat='stars' AND active=1"):
        first = name.split()[0]
        n = int(first) if first.isdecimal() else 10**9
        found[(n, i)] = with_icon(btn((first if icon else f"⭐ {first}") if first.isdecimal() else name, f"item:{i}", "success"), icon)
    if expand:
        have = {n for n, _ in found}
        for n in MORE:
            if n not in have: found[(n, 0)] = btn(f"⭐ {n}", f"qty:{n}", "success")
    bs = [found[k] for k in sorted(found)]
    rows = [bs[i:i+3] for i in range(0, len(bs), 3)]
    rows.append([btn("⬆️ Yig‘ish", "cat:stars", "success") if expand else btn("⬇️ Yoyish", "more", "success"),
                 btn("✏️ Miqdor kiritish", "custom", "success")])
    rows.append([btn("⬅️ Orqaga", "menu", "success")])
    send(uid, f"✅ Stars sotib olish uchun tanlang\n⭐ Nechta Stars sotib olmoqchisiz?\n\n"
              f"Minimal: 50 Stars\nNarx: {rate()} so‘m/Star\n\nQuyidagi tugmalardan foydalaning:", rows)

def api(method, **p):
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}",
                                 json.dumps(p).encode(), {"Content-Type": "application/json"})
    for _ in range(3):
        try:
            with urllib.request.urlopen(req, timeout=70) as r:
                return json.load(r).get("result")
        except urllib.error.HTTPError as e:
            body = json.load(e)
            if e.code == 429:
                time.sleep(body["parameters"]["retry_after"]); continue
            print(method, body.get("description")); return None
        except Exception as e:
            print(method, type(e).__name__); time.sleep(2); return None

def btn(text, data=None, style="danger", url=None):
    b = {"text": text, "style": style}
    b["url" if url else "callback_data"] = url or data
    return b

def send(chat, text, rows=None):
    p = dict(chat_id=chat, text=text, parse_mode="HTML")
    if rows: p["reply_markup"] = {"inline_keyboard": rows}
    res = api("sendMessage", **p)
    if res is None and rows and any("icon_custom_emoji_id" in b for r in rows for b in r):
        for r in rows:  # premium emoji rad etilsa, ikonkasiz yuboramiz
            for b in r: b.pop("icon_custom_emoji_id", None)
        res = api("sendMessage", **p)
    return res

def with_icon(b, icon):
    if icon: b["icon_custom_emoji_id"] = icon
    return b

def take_icon(msg):  # birinchi premium emojini matndan ajratib oladi
    text = msg.get("text") or ""
    for e in msg.get("entities", []):
        if e["type"] == "custom_emoji":
            raw = text.encode("utf-16-le")
            a, b = e["offset"] * 2, (e["offset"] + e["length"]) * 2
            return (raw[:a] + raw[b:]).decode("utf-16-le").strip(), e["custom_emoji_id"]
    return text.strip(), None

esc = lambda s: html.escape(str(s))
fmt = lambda n: f"{n:,}".replace(",", " ")
def setting(k):
    r = one("SELECT v FROM settings WHERE k=?", k)
    return r[0] if r else None
def setv(k, v): q("INSERT OR REPLACE INTO settings VALUES(?,?)", k, v)
def add_balance(uid, amount): q("UPDATE users SET balance=balance+? WHERE id=?", amount, uid)

CATS = {"stars": ("⭐ Stars", "success"), "gift": ("🎁 Gift", "success"), "premium": ("💎 Premium", "primary")}
state = {}  # uid -> (qadam, ma'lumot)

def menu(uid, username):
    name = "@" + username if username else "do‘stim"
    otziv = setting("otziv")
    rows = [[btn("⭐ Stars sotib olish", "cat:stars")],
            [btn("🎁 Gift sotib olish", "cat:gift")],
            [btn("💎 Premium sotib olish", "cat:premium")],
            [btn("🏆 Top sotib olganlar", "top"),
             btn("💬 Otziv kanal", url=otziv) if otziv else btn("💬 Otziv kanal", "nootziv")],
            [btn("💳 Hisobni to‘ldirish", "topup")],
            [btn("🎟 Promokod", "promo")]]
    bal = one("SELECT balance FROM users WHERE id=?", uid)[0]
    send(uid, f"Assalomu alaykum {esc(name)}\n\n💰 Balans: {fmt(bal)} so‘m\n\nQuyidagi tugmalardan birini tanlang", rows)

def not_joined(uid):
    out = []
    for (ch,) in q("SELECT chat FROM channels"):
        m = api("getChatMember", chat_id=ch, user_id=uid)
        if not m or m["status"] in ("left", "kicked"): out.append(ch)
    return out

def gate(uid):
    miss = not_joined(uid)
    if miss:
        rows = [[btn("📢 " + c, url="https://t.me/" + c[1:])] for c in miss]
        send(uid, "Botdan foydalanish uchun kanallarga obuna bo‘ling:", rows + [[btn("✅ Tekshirish", "menu")]])
    return not miss

def admin_panel():
    labels = [("📨 Xabar yuborish", "a:bc"), ("➕ Gift tugma", "a:add:gift"), ("➕ Stars tugma", "a:add:stars"),
              ("➕ Premium tugma", "a:add:premium"), ("✏️ Stars narxi", "a:price:stars"), ("⭐ 1 Star narxi", "a:rate"),
              ("✏️ Premium narxi", "a:price:premium"), ("✏️ Gift narxi", "a:price:gift"), ("📊 Statistika", "a:stat"),
              ("💳 Karta qo‘shish", "a:card"), ("📢 Majburiy obuna", "a:sub"), ("✅ Tasdiqlangan pullar", "a:paid"),
              ("👥 Balanslar", "a:bals"), ("🎟 Promokod", "a:promo"), ("💰 Balans +/−", "a:bal"),
              ("💬 Otziv kanal", "a:otziv"), ("🗑 Tugma o‘chirish", "a:del")]
    bs = [btn(t, d) for t, d in labels]
    send(ADMIN, "🛠 Admin panel", [bs[i:i+2] for i in range(0, len(bs), 2)])

def send_long(chat, lines):
    for i in range(0, max(len(lines), 1), 50):
        send(chat, "\n".join(lines[i:i+50]) or "Hozircha bo‘sh")

def admin_click(data):
    p = data.split(":")
    act = p[1]
    ask = {"rate": "Miqdor kiritishda 1 Star narxini yozing (so‘m):",
           "bc": "Hammaga yuboriladigan xabarni yuboring:",
           "card": "Karta raqami va egasini yozing:",
           "sub": "Kanal @username yuboring (bot kanalda admin bo‘lsin). O‘chirish: -@username",
           "promo": "Format: KOD SUMMA NECHTA\nMasalan: YANGI2027 5000 10",
           "bal": "Format: ID SUMMA (ayirish uchun minus)\nMasalan: 123456 -5000",
           "otziv": "Otziv kanal havolasini yuboring (https://t.me/...):"}
    if act in ask:
        state[ADMIN] = (act, None); send(ADMIN, ask[act] + "\n\nBekor qilish: /start")
    elif act == "del" and len(p) == 2:
        send(ADMIN, "Qaysi bo‘limdan o‘chiramiz?", [[btn(v[0], f"a:del:{k}")] for k, v in CATS.items()])
    elif act == "del":
        rows = [[btn(f"🗑 {n}", f"a:rm:{i}")] for i, n in
                q("SELECT id,name FROM items WHERE cat=? AND active=1", p[2])]
        send(ADMIN, "Qaysi tugmani o‘chiramiz?" if rows else "Bu bo‘limda tugma yo‘q", rows)
    elif act == "rm":
        r = one("SELECT name FROM items WHERE id=? AND active=1", int(p[2]))
        if r: send(ADMIN, f"«{esc(r[0])}» o‘chirilsinmi?",
                   [[btn("✅ Ha, o‘chirish", f"a:rmok:{p[2]}"), btn("❌ Yo‘q", "menu")]])
    elif act == "rmok":
        q("UPDATE items SET active=0 WHERE id=?", int(p[2])); send(ADMIN, "✅ O‘chirildi")
    elif act == "add":
        state[ADMIN] = ("add", p[2]); send(ADMIN, "Format: Nomi | narxi\nMasalan: 250 Stars | 50000\nBoshiga premium emoji qo‘yishingiz mumkin")
    elif act == "price":
        rows = [[btn(f"{n}: {fmt(pr)}", f"a:set:{i}")] for i, n, pr in
                q("SELECT id,name,price FROM items WHERE cat=? AND active=1", p[2])]
        send(ADMIN, "Qaysi birini o‘zgartirasiz?", rows)
    elif act == "set":
        state[ADMIN] = ("set", int(p[2])); send(ADMIN, "Yangi narxni yozing (0 — tugmani o‘chirish):")
    elif act == "stat":
        u = one("SELECT COUNT(*), COALESCE(SUM(balance),0) FROM users")
        o = one("SELECT COUNT(*), COALESCE(SUM(price),0) FROM orders WHERE status='done'")
        m = one("SELECT COALESCE(SUM(amount),0) FROM pays WHERE status='ok'")[0]
        w = one("SELECT COUNT(*) FROM orders WHERE status='new'")[0]
        send(ADMIN, f"👥 Foydalanuvchilar: {u[0]}\n💰 Balanslar: {fmt(u[1])}\n✅ Sotuvlar: {o[0]} ta, {fmt(o[1])}\n⏳ Kutilayotgan: {w}\n💳 Tushgan pul: {fmt(m)}")
    elif act == "paid":
        send_long(ADMIN, [f"#{i} | <code>{u}</code> | {fmt(a)}" for i, u, a in
                          q("SELECT id,uid,amount FROM pays WHERE status='ok' ORDER BY id DESC LIMIT 200")])
    elif act == "bals":
        send_long(ADMIN, [f"<code>{i}</code> @{esc(n or '-')} — {fmt(b)}" for i, n, b in
                          q("SELECT id,username,balance FROM users WHERE balance>0 ORDER BY balance DESC")])

def admin_input(msg, step, extra):
    t = (msg.get("text") or "").strip()
    if step == "bc":
        ok = 0
        for (uid,) in q("SELECT id FROM users"):
            ok += bool(api("copyMessage", chat_id=uid, from_chat_id=ADMIN, message_id=msg["message_id"]))
            time.sleep(0.05)
        send(ADMIN, f"Yuborildi: {ok}")
    elif step == "add":
        text, icon = take_icon(msg)
        name, price = [x.strip() for x in text.split("|")]
        assert name and int(price) > 0
        q("INSERT INTO items(cat,name,price,icon) VALUES(?,?,?,?)", extra, name, int(price), icon)
    elif step == "set":
        v = int(t.replace(" ", "")); assert v >= 0
        if v: q("UPDATE items SET price=? WHERE id=?", v, extra)
        else: q("UPDATE items SET active=0 WHERE id=?", extra)
    elif step == "rate": assert int(t) > 0; setv("rate", str(int(t)))
    elif step == "card": assert t; setv("card", t)
    elif step == "otziv": assert t.startswith("https://t.me/"); setv("otziv", t)
    elif step == "sub":
        if t.startswith("-@"): q("DELETE FROM channels WHERE chat=?", t[1:])
        else:
            assert t.startswith("@") and api("getChatMember", chat_id=t, user_id=ADMIN)
            q("INSERT OR IGNORE INTO channels VALUES(?)", t)
    elif step == "promo":
        code, amount, uses = t.split()
        assert int(amount) > 0 and int(uses) > 0
        q("INSERT OR REPLACE INTO promos VALUES(?,?,?)", code.upper(), int(amount), int(uses))
        q("DELETE FROM used WHERE code=?", code.upper())
    elif step == "bal":
        uid, amount = map(int, t.split())
        row = one("SELECT balance FROM users WHERE id=?", uid)
        assert row and row[0] + amount >= 0
        add_balance(uid, amount)
        send(uid, f"💰 Balansingiz o‘zgardi: {fmt(amount)} so‘m")
    if step != "bc": send(ADMIN, "✅ Saqlandi")

def as_admin(uid):
    global ADMIN
    if uid in ADMINS: ADMIN = uid
    return uid in ADMINS

def on_callback(c):
    uid, data = c["from"]["id"], c["data"]
    uname = c["from"].get("username")
    api("answerCallbackQuery", callback_query_id=c["id"])
    q("INSERT OR IGNORE INTO users(id) VALUES(?)", uid)
    q("UPDATE users SET username=? WHERE id=?", uname, uid)
    state.pop(uid, None) if not data.startswith("buy:ok") else None
    if data.startswith(("a:", "ord:", "pay:")):
        if not as_admin(uid): return
        if data.startswith("a:"): return admin_click(data)
        kind, i, res = data.split(":"); i = int(i)
        if kind == "ord":
            r = one("SELECT uid,name,price FROM orders WHERE id=? AND status='new'", i)
            if not r: return send(ADMIN, "Allaqachon ko‘rilgan")
            q("UPDATE orders SET status=? WHERE id=?", "done" if res == "y" else "cancel", i)
            if res == "n": add_balance(r[0], r[2])
            send(r[0], f"✅ Buyurtma #{i} bajarildi: {esc(r[1])}" if res == "y"
                 else f"❌ Buyurtma #{i} bekor qilindi, {fmt(r[2])} so‘m qaytarildi")
        else:
            r = one("SELECT uid,amount FROM pays WHERE id=? AND status='new'", i)
            if not r: return send(ADMIN, "Allaqachon ko‘rilgan")
            q("UPDATE pays SET status=? WHERE id=?", "ok" if res == "y" else "no", i)
            if res == "y": add_balance(r[0], r[1])
            send(r[0], f"✅ Hisobingizga {fmt(r[1])} so‘m qo‘shildi" if res == "y" else "❌ To‘lov rad etildi")
        return send(ADMIN, f"#{i}: {'✅ tasdiqlandi' if res == 'y' else '❌ rad etildi'}")
    if not gate(uid): return
    if data == "menu": menu(uid, uname)
    elif data in ("cat:stars", "more"): stars_screen(uid, data == "more")
    elif data == "custom":
        state[uid] = ("qty", None); send(uid, "Nechta Stars kerak? (50 dan 10 000 gacha)")
    elif data.startswith("qty:"): ask_target(uid, -int(data[4:]))
    elif data.startswith("cat:"):
        cat = data[4:]
        title, style = CATS[cat]
        rows = [[with_icon(btn(f"{n} — {fmt(p) + ' so‘m' if p else 'narx kutilmoqda'}", f"item:{i}", style), ic)]
                for i, n, p, ic in q("SELECT id,name,price,icon FROM items WHERE cat=? AND active=1", cat)]
        send(uid, f"{title} — tanlang:", rows + [[btn("⬅️ Orqaga", "menu", style)]])
    elif data.startswith("item:"): ask_target(uid, int(data[5:]))
    elif data == "buy:ok":
        st = state.pop(uid, None)
        if not st or st[0] != "confirm": return
        item, target, shown = st[1]
        r = product(item)
        if not r or r[1] != shown: return send(uid, "Narx o‘zgargan, qaytadan tanlang")
        name = f"{CATS[r[2]][0]}: {r[0]}"
        if db.execute("UPDATE users SET balance=balance-? WHERE id=? AND balance>=?", (shown, uid, shown)).rowcount == 0:
            return send(uid, "❗ Balans yetarli emas", [[btn("💳 Hisobni to‘ldirish", "topup")]])
        oid = db.execute("INSERT INTO orders(uid,name,target,price) VALUES(?,?,?,?)", (uid, name, target, shown)).lastrowid
        send(uid, f"⏳ Buyurtma #{oid} qabul qilindi. Tez orada yuboriladi.")
        for a in ADMINS: send(a, f"🛒 Buyurtma #{oid}\n{esc(name)}\nKimga: {esc(target)}\nXaridor: <code>{uid}</code>\nSumma: {fmt(shown)}",
             [[btn("✅ Bajarildi", f"ord:{oid}:y"), btn("❌ Bekor qilish", f"ord:{oid}:n")]])
    elif data == "top":
        rows = q("""SELECT u.username, SUM(o.price) s FROM orders o JOIN users u ON u.id=o.uid
                    WHERE o.status='done' GROUP BY u.id ORDER BY s DESC LIMIT 10""")
        send(uid, "🏆 Top xaridorlar\n\n" + ("\n".join(
            f"{i}. {'@' + n if n else 'Yashirin foydalanuvchi'} — {fmt(s)} so‘m" for i, (n, s) in enumerate(rows, 1)) or "Hozircha bo‘sh"))
    elif data == "topup":
        if not setting("card"): return send(uid, "To‘lov kartasi hali qo‘shilmagan")
        state[uid] = ("amount", None); send(uid, "Qancha to‘ldirmoqchisiz? (so‘m, kamida 1 000)")
    elif data == "promo":
        state[uid] = ("code", None); send(uid, "Promokodni yozing:")
    elif data == "nootziv": send(uid, "Otziv kanal hali qo‘shilmagan")

def on_message(m):
    if m["chat"]["type"] != "private": return
    uid, uname = m["from"]["id"], m["from"].get("username")
    t = (m.get("text") or "").strip()
    q("INSERT OR IGNORE INTO users(id) VALUES(?)", uid)
    q("UPDATE users SET username=? WHERE id=?", uname, uid)
    if t.startswith("/start"):
        state.pop(uid, None)
        if gate(uid): menu(uid, uname)
        return
    if t == "/admin":
        state.pop(uid, None)
        if as_admin(uid): admin_panel()
        return
    step, extra = state.get(uid, (None, None))
    if step in ("bc", "add", "set", "rate", "card", "sub", "promo", "bal", "otziv") and as_admin(uid):
        try:
            admin_input(m, step, extra); state.pop(uid, None)
        except (ValueError, AssertionError):
            send(uid, "❗ Format xato, qayta yuboring yoki /start")
        return
    if not gate(uid): return
    if step == "target":
        r = product(extra)
        name = t.lstrip("@")
        if not r or not (4 <= len(name) <= 32 and name.replace("_", "").isalnum()):
            return send(uid, "❗ To‘g‘ri @username yozing")
        state[uid] = ("confirm", (extra, "@" + name, r[1]))
        send(uid, f"{esc(r[0])}\nKimga: @{name}\nNarxi: {fmt(r[1])} so‘m\n\nTasdiqlaysizmi?",
             [[btn("✅ Tasdiqlash", "buy:ok", "success"), btn("❌ Bekor", "menu")]])
    elif step == "qty":
        v = t.replace(" ", "")
        if not (v.isdecimal() and 50 <= int(v) <= 10000): return send(uid, "❗ 50 dan 10 000 gacha son yozing")
        ask_target(uid, -int(v))
    elif step == "amount":
        v = t.replace(" ", "")
        if not (v.isdecimal() and 1000 <= int(v) <= 10_000_000): return send(uid, "❗ 1 000 dan 10 000 000 gacha son yozing")
        state[uid] = ("check", int(v))
        send(uid, f"💳 Karta: <code>{esc(setting('card'))}</code>\nSumma: {fmt(int(v))} so‘m\n\nTo‘lovdan keyin chek rasmini yuboring.")
    elif step == "check":
        if "photo" not in m: return send(uid, "Chekni rasm qilib yuboring")
        pid = db.execute("INSERT INTO pays(uid,amount) VALUES(?,?)", (uid, extra)).lastrowid
        state.pop(uid)
        for a in ADMINS: api("sendPhoto", chat_id=a, photo=m["photo"][-1]["file_id"],
            caption=f"💳 To‘lov #{pid}\nID: {uid}\nSumma: {fmt(extra)}",
            reply_markup={"inline_keyboard": [[btn("✅ Tasdiqlash", f"pay:{pid}:y"), btn("❌ Rad etish", f"pay:{pid}:n")]]})
        send(uid, "⏳ Chek adminga yuborildi")
    elif step == "code":
        code = t.upper(); state.pop(uid)
        r = one("SELECT amount FROM promos WHERE code=? AND uses>0", code)
        if not r or one("SELECT 1 FROM used WHERE code=? AND uid=?", code, uid):
            return send(uid, "❌ Promokod yaroqsiz yoki ishlatilgan")
        q("INSERT INTO used VALUES(?,?)", code, uid)
        q("UPDATE promos SET uses=uses-1 WHERE code=?", code)
        add_balance(uid, r[0]); send(uid, f"🎉 {fmt(r[0])} so‘m qo‘shildi")
    else:
        menu(uid, uname)

def health():  # Render Web Service uchun
    class H(BaseHTTPRequestHandler):
        def do_GET(s): s.send_response(200); s.end_headers(); s.wfile.write(b"ok")
        def do_HEAD(s): s.send_response(200); s.end_headers()  # UptimeRobot HEAD yuboradi
        def log_message(s, *a): pass
    HTTPServer(("0.0.0.0", int(os.environ["PORT"])), H).serve_forever()

def main():
    if os.getenv("PORT"): threading.Thread(target=health, daemon=True).start()
    api("setMyCommands", commands=[{"command": "start", "description": "Botni ishga tushirish"}])
    api("setChatMenuButton", menu_button={"type": "commands"})
    offset = 0
    while True:
        for u in api("getUpdates", offset=offset, timeout=50) or []:
            offset = u["update_id"] + 1
            try:
                if "message" in u: on_message(u["message"])
                elif "callback_query" in u: on_callback(u["callback_query"])
            except Exception as e:
                print("xato:", repr(e))
        time.sleep(0.2)

if __name__ == "__main__": main()
