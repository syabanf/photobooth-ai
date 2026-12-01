"""Backend photobooth WE Dusun Bambu.

Hanya pustaka standar Python, jadi tidak perlu build image.

AI penyatu foto (OpenAI):
  GET  /api/health
  POST /api/blend                      {"area":"danau","image":"data:image/jpeg;base64,..."}

Pesanan (pembayaran masih DUMMY, tidak ada uang yang ditagih):
  POST /api/orders                     {"areas":["danau","api"],"contact":"08..","frame":false}
  GET  /api/orders/<kode>              status, total, daftar foto
  POST /api/orders/<kode>/pay          {"method":"dummy"}   -> status "paid"
  POST /api/orders/<kode>/photos       {"area":"danau","image":"data:image/jpeg;base64,..."}  (setelah lunas)
  GET  /api/orders/<kode>/photo/<area>.jpg

Data: SQLite di /data/photobooth.db, foto pesanan di /data/orders/<kode>/<area>.jpg,
cache AI di /data/ai/<sha256>.jpg, hitungan AI harian di /data/ai/count-YYYYMMDD.txt.
"""
import base64
import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ.get("OPENAI_API_KEY", "").strip()
MODEL = os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2.6-flare").strip()
QUALITY = os.environ.get("OPENAI_IMAGE_QUALITY", "medium").strip()
SIZE = os.environ.get("OPENAI_IMAGE_SIZE", "1536x1024").strip()
DAILY_LIMIT = int(os.environ.get("AI_DAILY_LIMIT", "150"))
PAYMENT_MODE = os.environ.get("PAYMENT_MODE", "dummy").strip()
MAX_BYTES = 6 * 1024 * 1024
DATA = "/data"
AI_DIR = DATA + "/ai"
ORDER_DIR = DATA + "/orders"
DB_PATH = DATA + "/photobooth.db"
IMG_DIR = "/site/img"
LOCK = threading.Lock()

# harga contoh, sama dengan tabel di design/index.html
PRICE_STEPS = [25000, 45000, 60000, 75000]
PRICE_EXTRA = 15000
FRAME_PRICE = 25000

PROMPT_VERSION = "v3-latar-terkunci"
PROMPT = (
    "This is a rough composite: people photographed elsewhere have been pasted in front of a real "
    "location photo. Turn it into one natural, photorealistic photograph taken at that location. "
    "Relight the people so the direction, colour and softness of light match the scene, add natural "
    "contact shadows and ambient occlusion, and clean up the cut-out edges and hair. "
    "The final image must be crisp and tack sharp, with rich punchy contrast, deep blacks, clean "
    "highlights and clear micro-detail in faces, hair, fabric and foliage. Keep the background in "
    "focus. Avoid haze, softness, blur, flat or washed-out tones. "
    "Do not change who the people are: keep every face, expression, skin tone, hairstyle, hijab, "
    "clothing, pose, number of people and their position in the frame exactly as given. "
    "The background is a real photograph and must stay exactly as it is: do not redraw, replace, "
    "move, restyle or invent any part of it. Same buildings, plants, water, sky, signage and "
    "lettering, in the same place and at the same size. Only the people and their immediate edges "
    "may change. "
    "Do not add people, text, logos, watermarks or borders. Location: {area}, Dusun Bambu, Indonesia."
)

for d in (AI_DIR, ORDER_DIR):
    os.makedirs(d, exist_ok=True)


def db():
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


with db() as _c:
    _c.execute(
        "CREATE TABLE IF NOT EXISTS orders ("
        "code TEXT PRIMARY KEY, created TEXT NOT NULL, status TEXT NOT NULL, total INTEGER NOT NULL,"
        "areas TEXT NOT NULL, contact TEXT, frame INTEGER NOT NULL DEFAULT 0,"
        "pay_method TEXT, paid_at TEXT)"
    )


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def areas():
    """Area yang sah = berkas latar yang ada di design/img."""
    try:
        return {f[:-4] for f in os.listdir(IMG_DIR) if f.endswith(".jpg") and f not in ("antrean.jpg", "dusun-bambu.jpg")}
    except OSError:
        return set()


def price(n, frame):
    base = PRICE_STEPS[n - 1] if n <= len(PRICE_STEPS) else PRICE_STEPS[-1] + (n - len(PRICE_STEPS)) * PRICE_EXTRA
    return base + (FRAME_PRICE if frame else 0)


def new_code():
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # tanpa huruf/angka yang mirip
    return "".join(secrets.choice(alphabet) for _ in range(8))


def decode_jpeg(data_url):
    head, b64 = str(data_url).split(",", 1)
    raw = base64.b64decode(b64, validate=True)
    if not head.startswith("data:image/jpeg") or raw[:3] != b"\xff\xd8\xff":
        raise ValueError("bukan JPEG")
    return raw


def count_path():
    return os.path.join(AI_DIR, "count-%s.txt" % datetime.date.today().strftime("%Y%m%d"))


def used():
    try:
        return int(open(count_path()).read().strip() or 0)
    except (OSError, ValueError):
        return 0


def bump():
    with LOCK:
        n = used() + 1
        with open(count_path(), "w") as f:
            f.write(str(n))
        return n


def call_openai(jpeg, area):
    boundary = "----wedb" + uuid.uuid4().hex
    fields = {
        "model": MODEL,
        "prompt": PROMPT.format(area=area),
        "size": SIZE,
        "quality": QUALITY,
        "output_format": "jpeg",
        "n": "1",
    }
    body = b""
    for k, v in fields.items():
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode()
    body += (
        "--%s\r\nContent-Disposition: form-data; name=\"image[]\"; filename=\"draft.jpg\"\r\n"
        "Content-Type: image/jpeg\r\n\r\n" % boundary
    ).encode() + jpeg + ("\r\n--%s--\r\n" % boundary).encode()
    req = urllib.request.Request(
        "https://api.openai.com/v1/images/edits",
        data=body,
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "multipart/form-data; boundary=" + boundary},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=95) as r:
        out = json.loads(r.read())
    return base64.b64decode(out["data"][0]["b64_json"])


def order_json(row):
    code = row["code"]
    paid = row["status"] == "paid"
    photos = []
    if paid:
        for a in json.loads(row["areas"]):
            if os.path.exists(os.path.join(ORDER_DIR, code, a + ".jpg")):
                photos.append({"area": a, "url": "/api/orders/%s/photo/%s.jpg" % (code, a)})
    return {
        "code": code, "status": row["status"], "total": row["total"], "areas": json.loads(row["areas"]),
        "frame": bool(row["frame"]), "created": row["created"], "paid_at": row["paid_at"],
        "pay_method": row["pay_method"], "photos": photos,
    }


R_ORDER = re.compile(r"^/api/orders/([A-Z2-9]{8})$")
R_PAY = re.compile(r"^/api/orders/([A-Z2-9]{8})/pay$")
R_PHOTOS = re.compile(r"^/api/orders/([A-Z2-9]{8})/photos$")
R_PHOTO = re.compile(r"^/api/orders/([A-Z2-9]{8})/photo/([a-z0-9]+)\.jpg$")


class H(BaseHTTPRequestHandler):
    server_version = "wedb-api/2"

    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BYTES:
            raise ValueError("ukuran permintaan tidak sah")
        return json.loads(self.rfile.read(n))

    def get_order(self, code):
        with db() as c:
            return c.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()

    # ---------- GET ----------
    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        if path == "/api/health":
            return self.send(200, {"ok": True, "ai": bool(KEY), "used": used(), "limit": DAILY_LIMIT,
                                   "model": MODEL, "payment": PAYMENT_MODE})
        m = R_ORDER.match(path)
        if m:
            row = self.get_order(m.group(1))
            return self.send(200, order_json(row)) if row else self.send(404, {"error": "pesanan tidak ditemukan"})
        m = R_PHOTO.match(path)
        if m:
            row = self.get_order(m.group(1))
            f = os.path.join(ORDER_DIR, m.group(1), m.group(2) + ".jpg")
            if not row or row["status"] != "paid" or not os.path.exists(f):
                return self.send(404, {"error": "foto tidak ditemukan"})
            data = open(f, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", 'inline; filename="we-dusun-bambu-%s-%s.jpg"' % (m.group(1), m.group(2)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            return self.wfile.write(data)
        self.send(404, {"error": "tidak ditemukan"})

    # ---------- POST ----------
    def do_POST(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        try:
            req = self.body()
        except Exception:
            return self.send(400, {"error": "format permintaan salah"})
        if path == "/api/blend":
            return self.blend(req)
        if path == "/api/orders":
            return self.create_order(req)
        m = R_PAY.match(path)
        if m:
            return self.pay(m.group(1), req)
        m = R_PHOTOS.match(path)
        if m:
            return self.add_photo(m.group(1), req)
        self.send(404, {"error": "tidak ditemukan"})

    def create_order(self, req):
        picked = req.get("areas")
        valid = areas()
        if not isinstance(picked, list) or not picked or len(set(picked)) != len(picked) or any(a not in valid for a in picked):
            return self.send(400, {"error": "daftar area tidak sah"})
        frame = bool(req.get("frame"))
        contact = str(req.get("contact") or "")[:120]
        code = new_code()
        with db() as c:
            c.execute("INSERT INTO orders(code,created,status,total,areas,contact,frame) VALUES(?,?,?,?,?,?,?)",
                      (code, now(), "pending", price(len(picked), frame), json.dumps(picked), contact, int(frame)))
        self.send(201, order_json(self.get_order(code)))

    def pay(self, code, req):
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if PAYMENT_MODE != "dummy" or req.get("method") != "dummy":
            return self.send(400, {"error": "hanya pembayaran dummy yang tersedia"})
        if row["status"] != "paid":
            with db() as c:
                c.execute("UPDATE orders SET status='paid', pay_method='dummy', paid_at=? WHERE code=?", (now(), code))
        self.send(200, order_json(self.get_order(code)))

    def add_photo(self, code, req):
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if row["status"] != "paid":
            return self.send(402, {"error": "pesanan belum lunas"})
        area = str(req.get("area", ""))
        if area not in json.loads(row["areas"]):
            return self.send(400, {"error": "area bukan bagian pesanan"})
        try:
            jpeg = decode_jpeg(req.get("image", ""))
        except Exception:
            return self.send(400, {"error": "gambar harus JPEG"})
        os.makedirs(os.path.join(ORDER_DIR, code), exist_ok=True)
        with open(os.path.join(ORDER_DIR, code, area + ".jpg"), "wb") as f:
            f.write(jpeg)
        self.send(200, order_json(self.get_order(code)))

    def blend(self, req):
        if not KEY:
            return self.send(503, {"error": "kunci OpenAI belum diisi di .env"})
        area = str(req.get("area", ""))
        if area not in areas():
            return self.send(400, {"error": "area tidak dikenal"})
        try:
            jpeg = decode_jpeg(req.get("image", ""))
        except Exception:
            return self.send(400, {"error": "gambar harus JPEG"})
        key = hashlib.sha256(jpeg + ("|".join([area, MODEL, QUALITY, PROMPT_VERSION])).encode()).hexdigest()
        path = os.path.join(AI_DIR, key + ".jpg")
        if os.path.exists(path):
            out = open(path, "rb").read()
            return self.send(200, {"image": "data:image/jpeg;base64," + base64.b64encode(out).decode(), "cached": True})
        if used() >= DAILY_LIMIT:
            return self.send(429, {"error": "batas harian AI tercapai"})
        bump()
        try:
            out = call_openai(jpeg, area)
        except urllib.error.HTTPError as e:
            detail = e.read()[:400].decode("utf-8", "replace")
            print("openai http", e.code, detail, flush=True)
            return self.send(502, {"error": "OpenAI menolak permintaan (%s)" % e.code})
        except Exception as e:  # jaringan, timeout, bentuk jawaban tak terduga
            print("openai error", repr(e), flush=True)
            return self.send(502, {"error": "OpenAI tidak menjawab"})
        with open(path, "wb") as f:
            f.write(out)
        self.send(200, {"image": "data:image/jpeg;base64," + base64.b64encode(out).decode(), "cached": False})

    def log_message(self, fmt, *args):
        print("%s %s" % (self.address_string(), fmt % args), flush=True)


if __name__ == "__main__":
    print("wedb-api siap, ai=%s model=%s batas=%s bayar=%s" % (bool(KEY), MODEL, DAILY_LIMIT, PAYMENT_MODE), flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
