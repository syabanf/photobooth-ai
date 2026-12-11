"""Layanan pembayaran cloud photobooth WE Dusun Bambu.

Hanya layanan ini yang memegang server key Midtrans. Server booth (api/server.py) di LAN memanggilnya dengan
PAY_TOKEN, dan Midtrans mengirim webhook ke sini karena server booth tidak punya alamat publik.

  GET  /health                     tanpa token
  POST /notify                     webhook Midtrans, tanda tangan SHA512 diperiksa
  GET  /v1/info                    (Bearer) lingkungan, 4 karakter terakhir server key, alamat webhook
  GET  /v1/test                    (Bearer) uji server key ke Midtrans
  GET  /v1/notifications?after=N   (Bearer) webhook sah sesudah id N (paling banyak 100) dan id terakhir
  POST /v1/midtrans/v2/charge      (Bearer) diteruskan ke Midtrans, hanya QRIS
  GET  /v1/midtrans/v2/<id>/status (Bearer) diteruskan ke Midtrans
  POST /v1/midtrans/v2/<id>/cancel (Bearer) diteruskan ke Midtrans
  POST /v1/midtrans/v2/<id>/refund (Bearer) diteruskan ke Midtrans
"""
import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SERVER_KEY = os.environ.get("MIDTRANS_SERVER_KEY", "").strip()
SIGNATURE_KEY = os.environ.get("MIDTRANS_SIGNATURE_KEY", "").strip()
TOKEN = os.environ.get("PAY_TOKEN", "").strip()
# alamat publik layanan ini; dikirim di setiap tagihan (X-Override-Notification), jadi dashboard Midtrans tidak perlu diubah
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")
ENV = "production" if SERVER_KEY and not SERVER_KEY.startswith("SB-") else "sandbox"
BASE = os.environ.get("MIDTRANS_BASE_URL") or {"sandbox": "https://api.sandbox.midtrans.com",
                                               "production": "https://api.midtrans.com"}[ENV]
DB = os.environ.get("DB_PATH", "/data/payment.db")
PROXY = re.compile(r"^/v1/midtrans(/v2/(?:charge|[A-Za-z0-9_-]{1,64}/(status|cancel|refund)))$")


def db():
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def midtrans(method, path, body=None, headers=None, timeout=20):
    """Panggil Midtrans; kembalikan (kode HTTP, isi JSON)."""
    auth = base64.b64encode((SERVER_KEY + ":").encode()).decode()
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": "Basic " + auth, "Accept": "application/json",
                                          "Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


class H(BaseHTTPRequestHandler):
    server_version = "wedb-pay"

    def log_message(self, fmt, *args):
        pass

    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 64 * 1024:
            raise ValueError("badan permintaan terlalu besar")
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def authed(self):
        got = self.headers.get("Authorization", "")
        if TOKEN and hmac.compare_digest(got.encode(), ("Bearer " + TOKEN).encode()):
            return True
        self.send(401, {"error": "token salah"})
        return False

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/health":
            return self.send(200, {"ok": True, "env": ENV, "ready": bool(SERVER_KEY and TOKEN)})
        if not self.authed():
            return
        if url.path == "/v1/info":
            return self.send(200, {"env": ENV, "has_server_key": bool(SERVER_KEY), "key_hint": "…" + SERVER_KEY[-4:] if SERVER_KEY else "",
                                   "has_signature_key": bool(SIGNATURE_KEY),
                                   "notify_url": PUBLIC_URL + "/notify" if PUBLIC_URL else ""})
        if url.path == "/v1/test":
            return self.key_test()
        if url.path == "/v1/notifications":
            try:
                after = int(urllib.parse.parse_qs(url.query).get("after", ["0"])[0])
            except ValueError:
                after = 0
            with db() as c:
                rows = c.execute("SELECT id, at, order_id, state FROM notifications WHERE id>? ORDER BY id LIMIT 100",
                                 (after,)).fetchall()
                last = c.execute("SELECT COALESCE(MAX(id), 0) FROM notifications").fetchone()[0]
            return self.send(200, {"items": [dict(r) for r in rows], "last": last})
        self.proxy("GET", url.path)

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            req = self.body()
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        if path == "/notify":
            return self.notify(req)
        if self.authed():
            self.proxy("POST", path, req)

    def proxy(self, method, path, req=None):
        m = PROXY.match(path)
        if not m or (method == "GET") != (m.group(2) == "status"):
            return self.send(404, {"error": "tidak ditemukan"})
        if not SERVER_KEY:
            return self.send(503, {"error": "MIDTRANS_SERVER_KEY belum diisi di layanan pembayaran"})
        headers = None
        if m.group(1) == "/v2/charge":
            if not isinstance(req, dict) or req.get("payment_type") != "qris":
                return self.send(400, {"error": "hanya tagihan QRIS"})
            headers = {"X-Override-Notification": PUBLIC_URL + "/notify"} if PUBLIC_URL else None
        try:
            st, j = midtrans(method, m.group(1), req, headers)
        except Exception as e:  # jaringan putus, DNS, timeout
            print("midtrans error", m.group(1), repr(e), flush=True)
            return self.send(502, {"error": "Midtrans tidak bisa dihubungi"})
        self.send(st, j)

    def notify(self, req):
        """Tanda tangan = SHA512(order_id + status_code + gross_amount + signature secret key, atau server key bila
        signature key kosong). Isi webhook hanya penanda: server booth tetap bertanya Get Status sebelum mencatat lunas."""
        ref = str(req.get("order_id", ""))
        raw = ref + str(req.get("status_code", "")) + str(req.get("gross_amount", "")) + (SIGNATURE_KEY or SERVER_KEY)
        if not SERVER_KEY or not hmac.compare_digest(hashlib.sha512(raw.encode()).hexdigest(), str(req.get("signature_key", "")).lower()):
            print("webhook tanda tangan salah", ref, flush=True)
            return self.send(403, {"error": "tanda tangan notifikasi tidak cocok"})
        with db() as c:
            c.execute("INSERT INTO notifications (at, order_id, state, body) VALUES (?,?,?,?)",
                      (datetime.datetime.now().isoformat(timespec="seconds"), ref[:80], str(req.get("transaction_status", ""))[:30],
                       json.dumps({k: v for k, v in req.items() if k != "signature_key"})[:4000]))
            c.execute("DELETE FROM notifications WHERE id <= (SELECT MAX(id) FROM notifications) - 5000")
        self.send(200, {"ok": True})

    def key_test(self):
        """Tanya status order_id acak. Kunci sah dijawab 404 (transaksi tidak ada), kunci salah 401."""
        if not SERVER_KEY:
            return self.send(200, {"ok": False, "message": "MIDTRANS_SERVER_KEY belum diisi di layanan pembayaran."})
        try:
            st, j = midtrans("GET", "/v2/uji-%s/status" % uuid.uuid4().hex[:12])
        except Exception as e:
            return self.send(200, {"ok": False, "message": "Midtrans tidak bisa dihubungi (%s)" % type(e).__name__})
        if str(j.get("status_code") or st) in ("401", "403"):
            return self.send(200, {"ok": False, "message": "Midtrans menolak server key di layanan pembayaran."})
        self.send(200, {"ok": True, "message": "Midtrans menerima server key (%s)." % ENV})


if __name__ == "__main__":
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE IF NOT EXISTS notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, order_id TEXT, "
                  "state TEXT, body TEXT)")
    print("wedb-pay siap, env=%s key=%s token=%s webhook=%s" % (ENV, bool(SERVER_KEY), bool(TOKEN), PUBLIC_URL or "-"), flush=True)
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8100"))), H).serve_forever()
