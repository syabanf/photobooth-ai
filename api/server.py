"""Backend photobooth WE Dusun Bambu.

Hanya pustaka standar Python, jadi tidak perlu build image.

Spesifikasi OpenAPI 3.1 semua endpoint: GET /api/openapi.json (api/openapi.json), dibaca di /api.html.

AI penyatu foto (OpenAI):
  GET  /api/health
  POST /api/blend                      {"area":"danau","image":"data:image/jpeg;base64,..."}

Pesanan:
  POST /api/orders                     {"areas":["danau","api"],"contact":"08..","frame":false,"print":true}
                                       areas [] = bayar dulu: area tercatat saat foto pertama diunggah,
                                       harga PRICE_PRINT (cetak 4R + softcopy) atau PRICE_SOFT bila "print":false
  GET  /api/orders/<kode>              status, total, daftar foto
  POST /api/orders/<kode>/charge       buat tagihan: QRIS Midtrans, atau {"provider":"simulasi"}
  GET  /api/orders/<kode>/status       status bayar; pesanan Midtrans yang masih menunggu dicek ke Midtrans
  POST /api/orders/<kode>/pay          {"method":"dummy"}   -> status "paid" (hanya mode simulasi)
  POST /api/payment/notify             webhook Midtrans (tanda tangan SHA512 diperiksa)
  GET  /api/payment/settings           (header X-Admin-Pin) mode dan lingkungan dari server key, 4 karakter terakhirnya
  POST /api/payment/settings           (header X-Admin-Pin) {"server_key","signature_key","expiry","notify_url"}; null menghapus key
  POST /api/orders/<kode>/cancel       batalkan QRIS yang belum dibayar (kiosk menutup layar QR)
  POST /api/admin/orders/<kode>/refund (header X-Admin-Pin) {"amount":..,"reason":".."} refund Midtrans, penuh atau sebagian
  POST /api/admin/orders/<kode>/cancel (header X-Admin-Pin) {"reason":".."} batalkan QR yang menunggu
  POST /api/admin/orders/<kode>/mark-paid (header X-Admin-Pin) {"reference":".."} tandai lunas manual
  GET  /api/admin/orders/<kode>/midtrans (header X-Admin-Pin) transaksi menurut Midtrans, status ikut disamakan
  GET  /api/admin/payments?from=&to=&status=&method=&q=  (header X-Admin-Pin) daftar pembayaran + ringkasan
  GET  /api/admin/payments.csv?...     (header X-Admin-Pin) daftar yang sama sebagai CSV
  GET  /api/payment/events             (header X-Admin-Pin) 50 catatan terakhir: tagihan, webhook, status, batal, refund
  POST /api/payment/reset              (header X-Admin-Pin) hapus simpanan, kembali ke nilai .env
  POST /api/payment/test               (header X-Admin-Pin) uji kunci Midtrans
  GET  /api/admin/sales?from=&to=      (header X-Admin-Pin) rekap penjualan per hari, area, metode
  GET  /api/admin/sales.csv?from=&to=  (header X-Admin-Pin) daftar pesanan lunas sebagai CSV
  POST /api/orders/<kode>/photos       {"area":"danau","image":"data:image/jpeg;base64,..."}  (setelah lunas)
  GET  /api/orders/<kode>/photo/<area>.jpg

Kamera antrean lewat RTSP (browser tidak bisa membuka RTSP, jadi camera/agent.py yang mengambil frame):
  GET  /api/camera                     sumber aktif + status, tanpa alamat kamera
  GET  /api/camera/settings            (header X-Admin-Pin) pengaturan, kata sandi kamera disamarkan
  POST /api/camera/settings            (header X-Admin-Pin) simpan pengaturan
  GET  /api/camera/agent               (header X-Camera-Token) pengaturan lengkap untuk agen
  POST /api/camera/status              (header X-Camera-Token) laporan agen
  POST /api/captures                   (header X-Camera-Token) badan = JPEG satu frame
  GET  /api/captures                   daftar frame terbaru
  GET  /api/captures/<id>.jpg

Printer foto (printer/agent.py di komputer yang tersambung kabel USB ke printer, token sama dengan agen kamera):
  GET  /api/print/next                 (header X-Camera-Token) ambil satu tugas cetak, {"job": null} bila kosong
  POST /api/print/status               (header X-Camera-Token) {"state":"ok|error","printer":"..","message":".."}
  POST /api/print/<id>                 (header X-Camera-Token) {"ok":true} atau {"ok":false,"message":".."}
  GET  /api/orders/<kode>/print        status cetak untuk layar Cetak
  POST /api/admin/orders/<kode>/print  (header X-Admin-Pin) cetak ulang foto pesanan

Bantuan petugas dan denyut kiosk:
  POST /api/help                       {"category":"screen|payment|photo|print","screen":"..","code":"..","booth":".."}
  GET  /api/help/<id>                  status permintaan untuk kiosk
  GET  /api/admin/help?status=open|done|all  (header X-Admin-Pin) antrean bantuan + riwayat tindakan
  POST /api/admin/help/<id>            (header X-Admin-Pin) {"action":"accept|handle|resolve","staff":"..","note":".."}
  POST /api/kiosk/beat                 {"booth":"..","screen":"..","code":".."} tiap 10 detik; jawabannya bisa {"reload":true}
  GET  /api/admin/kiosks               (header X-Admin-Pin) denyut terakhir tiap kiosk
  POST /api/admin/kiosks/<booth>/reload (header X-Admin-Pin) muat ulang kiosk tanpa menghapus pesanan

Data: SQLite di /data/photobooth.db, foto pesanan di /data/orders/<kode>/<area>.jpg,
cache AI di /data/ai/<sha256>.jpg, hitungan AI harian di /data/ai/count-YYYYMMDD.txt,
pengaturan kamera di /data/camera.json, frame kamera di /data/captures/<id>.jpg,
pengaturan pembayaran (termasuk kunci server Midtrans) di /data/payment.json (mode 600).
"""
import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ.get("OPENAI_API_KEY", "").strip()
MODEL = os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2.6-flare").strip()
QUALITY = os.environ.get("OPENAI_IMAGE_QUALITY", "medium").strip()
SIZE = os.environ.get("OPENAI_IMAGE_SIZE", "1536x1024").strip()
DAILY_LIMIT = int(os.environ.get("AI_DAILY_LIMIT", "150"))
PAYMENT_MODE = os.environ.get("PAYMENT_MODE", "dummy").strip()
ADMIN_PIN = os.environ.get("ADMIN_PIN", "").strip()
CAMERA_TOKEN = os.environ.get("CAMERA_TOKEN", "").strip()
MAX_BYTES = 6 * 1024 * 1024
DATA = os.environ.get("DATA_DIR", "/data")
AI_DIR = DATA + "/ai"
ORDER_DIR = DATA + "/orders"
CAP_DIR = DATA + "/captures"
CAM_FILE = DATA + "/camera.json"
PAY_FILE = DATA + "/payment.json"
DB_PATH = DATA + "/photobooth.db"
IMG_DIR = os.environ.get("IMG_DIR", "/site/img")
LOCK = threading.Lock()

# kamera: "kiosk" = webcam di perangkat kiosk (lewat browser), "rtsp" = kamera IP lewat agen
CAM_DEFAULT = {"source": "kiosk", "rtsp_url": "", "transport": "tcp", "interval": 10, "mirror": False, "keep": 60}
CAM_STATUS = {"state": "idle", "message": "", "at": 0, "last_frame": 0, "seen": 0}  # seen = agen terakhir bertanya
PIN_FAILS = []
LAST_SYNC = {}  # pay_ref -> waktu terakhir status ditanyakan ke Midtrans
PRINT_STATUS = {"state": "idle", "message": "", "printer": "", "os": "", "seen": 0}  # laporan agen printer
PRINT_MAX_AGE = 20 * 60  # tugas yang menunggu lebih lama (printer mati, tamu sudah pergi) tidak dicetak otomatis
PRINT_STUCK = 10 * 60  # tugas "printing" tanpa laporan selama ini dianggap gagal

# pesanan bayar dulu (satu foto): cetak 4R + softcopy, atau softcopy saja. Kiosk membaca keduanya dari /api/health.
PRICE_PRINT = int(os.environ.get("PRICE_PRINT") or 25000)
PRICE_SOFT = int(os.environ.get("PRICE_SOFT") or 15000)
# harga contoh untuk pesanan beberapa area sekaligus
PRICE_STEPS = [25000, 45000, 60000, 75000]
PRICE_EXTRA = 15000
FRAME_PRICE = 25000

PROMPT_VERSION = "v4-pose-baru"
# Dari foto antrean hanya wajah dan penampilan yang dipakai. AI menata ulang pose supaya orangnya tampak
# berdiri di lokasi itu. Draf bisa berisi orang dari beberapa jepretan berbeda (gabung foto di kiosk).
PROMPT = (
    "This is a rough draft: people photographed in front of a plain wall, sometimes taken from several "
    "separate photos, have been pasted in front of a real location photo. Create one natural, photorealistic "
    "souvenir photograph of these same people visiting that location together. "
    "Keep each person's identity exactly: the same face, facial features, expression, skin tone, age, "
    "hairstyle, hijab, glasses and clothing. Keep the same number of people; do not add or remove anyone. "
    "Their pose, body position and framing are only a rough guide and should change: show them standing "
    "naturally in the scene as one group posing for the camera, close together like friends or family, "
    "with their feet on the ground or path, at the correct size and perspective for where they stand. "
    "Show them from the knees or feet up when the scene allows. Light them like the scene: same direction, "
    "colour and softness of light, with contact shadows on the ground. "
    "The final image must be crisp and tack sharp, with rich contrast and clear detail in faces, hair, fabric "
    "and foliage. Keep the background in focus. "
    "The background is a real place and must stay recognisable: keep the same buildings, plants, water, sky, "
    "signage and lettering in the same place; the people may stand in front of part of it. "
    "Do not add text, logos, watermarks or borders. Location: {area}, Dusun Bambu, Indonesia."
)

for d in (AI_DIR, ORDER_DIR, CAP_DIR):
    os.makedirs(d, exist_ok=True)


# ---------- kamera ----------
def cam_load():
    cfg = dict(CAM_DEFAULT)
    try:
        with open(CAM_FILE) as f:
            cfg.update({k: v for k, v in json.load(f).items() if k in CAM_DEFAULT})
    except (OSError, ValueError):
        pass
    return cfg


def cam_save(cfg):
    tmp = CAM_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CAM_FILE)


def cam_validate(req, old):
    cfg = dict(old)
    src = req.get("source")
    if src not in ("kiosk", "rtsp"):
        raise ValueError("sumber kamera harus kiosk atau rtsp")
    cfg["source"] = src
    url = str(req.get("rtsp_url") or "").strip()
    if url and not re.match(r"^rtsps?://[^\s\"'<>\\]{3,480}$", url):
        raise ValueError("alamat harus diawali rtsp:// dan tanpa spasi")
    if src == "rtsp" and not url:
        raise ValueError("alamat RTSP belum diisi")
    cfg["rtsp_url"] = url
    cfg["transport"] = "udp" if req.get("transport") == "udp" else "tcp"
    cfg["interval"] = max(2, min(60, int(req.get("interval") or 10)))
    cfg["keep"] = max(20, min(200, int(req.get("keep") or 60)))
    cfg["mirror"] = bool(req.get("mirror"))
    return cfg


def cam_status():
    s = dict(CAM_STATUS)
    # agen membaca pengaturan tiap 5 detik; diam lebih dari 30 detik berarti agen mati
    s["agent_alive"] = time.time() - s.pop("seen") < 30
    s["frame_age"] = int(time.time() - s["last_frame"]) if s["last_frame"] else None
    return s


def cap_list(limit=30):
    try:
        ids = sorted((f[:-4] for f in os.listdir(CAP_DIR) if re.match(r"^\d{13}\.jpg$", f)), reverse=True)
    except OSError:
        ids = []
    return ids[:limit]


def cap_prune(keep):
    for old in cap_list(10000)[keep:]:
        try:
            os.remove(os.path.join(CAP_DIR, old + ".jpg"))
        except OSError:
            pass


# ---------- pembayaran ----------
# Server key Midtrans menentukan semuanya, sama seperti booth virtual-try-on: tanpa key = QRIS simulasi,
# key "SB-Mid-server-" = sandbox (tanpa uang sungguhan), key "Mid-server-" = production.
# Signature secret key (opsional) memeriksa webhook; selama kosong, server key yang dipakai, sesuai Midtrans.
# Nilai bawaan dari .env (MIDTRANS_SERVER_KEY dipakai bila PAYMENT_MODE=midtrans). Simpanan di halaman
# pengaturan (data/payment.json, mode 600) menimpanya.
PAY_DEFAULT = {"server_key": os.environ.get("MIDTRANS_SERVER_KEY", "").strip() if PAYMENT_MODE == "midtrans" else "",
               "signature_key": os.environ.get("MIDTRANS_SIGNATURE_KEY", "").strip(), "expiry": 5,
               "notify_url": os.environ.get("MIDTRANS_NOTIFY_URL", "").strip()}
MIDTRANS_BASE = {"sandbox": "https://api.sandbox.midtrans.com", "production": "https://api.midtrans.com"}
SERVER_KEY = re.compile(r"^(SB-)?Mid-server-[A-Za-z0-9_-]{8,}$")
SIGNATURE_KEY = re.compile(r"^[A-Za-z0-9_-]{16,200}$")
PAID_STATES = ("settlement", "capture")
DEAD_STATES = ("expire", "cancel", "deny", "failure")


def pay_load():
    cfg = dict(PAY_DEFAULT)
    try:
        with open(PAY_FILE) as f:
            cfg.update({k: v for k, v in json.load(f).items() if k in PAY_DEFAULT})
    except (OSError, ValueError):
        pass
    key = cfg["server_key"]
    cfg["mode"] = "midtrans" if key else "simulasi"
    cfg["env"] = "production" if key and not key.startswith("SB-") else "sandbox"
    return cfg


def pay_save(cfg):
    tmp = PAY_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({k: cfg[k] for k in PAY_DEFAULT}, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, PAY_FILE)


def pay_public(cfg):
    """Pengaturan untuk browser admin: key tidak pernah dikirim, hanya empat karakter terakhir server key."""
    return {"mode": cfg["mode"], "env": cfg["env"], "has_server_key": bool(cfg["server_key"]),
            "key_hint": "…" + cfg["server_key"][-4:] if cfg["server_key"] else "",
            "has_signature_key": bool(cfg["signature_key"]), "expiry": cfg["expiry"], "notify_url": cfg["notify_url"],
            "source": "admin" if os.path.exists(PAY_FILE) else "env"}


def pay_validate(req, old):
    """Hanya kolom yang dikirim yang berubah. null menghapus key."""
    cfg = dict(old)
    for field, rx, msg in (
            ("server_key", SERVER_KEY, 'server key Midtrans diawali "SB-Mid-server-" (sandbox) atau "Mid-server-" (production)'),
            ("signature_key", SIGNATURE_KEY, "signature secret key tidak dikenal, salin ulang dari dashboard Midtrans: Settings, Access Keys")):
        if field in req:
            value = "" if req[field] is None else str(req[field]).strip()
            if req[field] is not None and not rx.match(value):
                raise ValueError(msg)
            cfg[field] = value
    if "expiry" in req:
        cfg["expiry"] = max(5, min(60, int(req["expiry"] or 5)))
    if "notify_url" in req:
        # Midtrans hanya mengirim webhook ke https publik dengan sertifikat sah: tolak localhost, IP LAN, dan .local
        url = str(req["notify_url"] or "").strip()
        host = urllib.parse.urlsplit(url).hostname or ""
        if url and (not url.startswith("https://") or len(url) > 255 or "," in url or host == "localhost"
                    or host.endswith((".local", ".lan", ".test")) or re.match(r"^(127|10|192\.168|172\.(1[6-9]|2\d|3[01]))\.", host)):
            raise ValueError("notification URL harus https:// dengan domain publik")
        cfg["notify_url"] = url
    return cfg


def midtrans(cfg, method, path, body=None, timeout=20, headers=None):
    """Panggil Midtrans; kembalikan (kode HTTP, isi JSON). MIDTRANS_BASE_URL hanya untuk uji lokal."""
    base = os.environ.get("MIDTRANS_BASE_URL") or MIDTRANS_BASE[cfg["env"]]
    auth = base64.b64encode((cfg["server_key"] + ":").encode()).decode()
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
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


def pay_log(ref, source, tx):
    with db() as c:
        c.execute("INSERT INTO pay_events (at, ref, source, state, code, body) VALUES (?,?,?,?,?,?)",
                  (now(), ref, source, str(tx.get("transaction_status") or ""), str(tx.get("status_code") or ""),
                   json.dumps({k: v for k, v in tx.items() if k != "signature_key"})[:2000]))
        c.execute("DELETE FROM pay_events WHERE id <= (SELECT MAX(id) FROM pay_events) - 2000")


def mt_status(cfg, ref, timeout=20):
    """Status transaksi dari Midtrans, atau None bila gagal atau bukan transaksi ini."""
    try:
        st, j = midtrans(cfg, "GET", "/v2/%s/status" % urllib.parse.quote(ref), timeout=timeout)
    except Exception as e:
        print("midtrans status error", ref, repr(e), flush=True)
        return None
    return j if st < 300 and str(j.get("order_id")) == ref else None


def mt_cancel(cfg, ref):
    """Batalkan QRIS yang menunggu. Selain 200 (misalnya 412: baru saja dibayar), ambil status terbaru."""
    try:
        _, j = midtrans(cfg, "POST", "/v2/%s/cancel" % urllib.parse.quote(ref), timeout=10)
        pay_log(ref, "cancel", j)
    except Exception as e:
        print("midtrans cancel error", repr(e), flush=True)
        j = {}
    if str(j.get("status_code")) != "200" or str(j.get("order_id")) != ref:
        j = mt_status(cfg, ref, timeout=10)
    return apply_status(ref, j) if j else None


def end_pending(row):
    """Batalkan QR Midtrans yang masih menunggu. Kembalikan baris terbaru: bisa sudah lunas bila tamu membayar
    tepat sebelum dibatalkan."""
    cfg = pay_load()
    if row["pay_ref"] and row["pay_state"] == "pending" and cfg["server_key"] and cfg["env"] == row["pay_env"]:
        return mt_cancel(cfg, row["pay_ref"]) or row
    return row


def mt_sync(row, cfg):
    """Tanyakan pesanan yang belum lunas ke Midtrans dan terapkan statusnya. Kembalikan baris terbaru."""
    if row["status"] == "paid" or not row["pay_ref"] or row["pay_state"] in DEAD_STATES:
        return row
    t = time.time()
    with LOCK:  # beberapa tab kiosk atau pemeriksa berkala: satu pertanyaan ke Midtrans per pesanan tiap 2 detik
        if t - LAST_SYNC.get(row["pay_ref"], 0) < 2:
            return row
        LAST_SYNC[row["pay_ref"]] = t
        if len(LAST_SYNC) > 500:
            LAST_SYNC.clear()
    j = cfg["server_key"] and cfg["env"] == row["pay_env"] and mt_status(cfg, row["pay_ref"])
    if not j:
        return row
    if j.get("transaction_status") != row["pay_state"]:
        pay_log(row["pay_ref"], "status", j)
    return apply_status(row["pay_ref"], j) or row


def reconcile_loop():
    """Server LAN tidak menerima webhook, dan kiosk berhenti bertanya bila browsernya ditutup. Tiap menit, pesanan
    Midtrans yang masih menunggu (24 jam terakhir) dicek ulang, jadi tamu yang sudah membayar tetap tercatat lunas."""
    while True:
        time.sleep(60)
        try:
            cfg = pay_load()
            if cfg["mode"] != "midtrans" or not cfg["server_key"]:
                continue
            since = (datetime.datetime.now() - datetime.timedelta(hours=24)).isoformat(timespec="seconds")
            with db() as c:
                rows = c.execute("SELECT * FROM orders WHERE status!='paid' AND pay_state='pending' AND pay_env=? "
                                 "AND created>=? ORDER BY created DESC LIMIT 20", (cfg["env"], since)).fetchall()
            for row in rows:
                mt_sync(row, cfg)
        except Exception as e:  # jangan sampai pemeriksa berhenti karena satu kesalahan
            print("rekonsiliasi midtrans error", repr(e), flush=True)


def status_json(row):
    return {"code": row["code"], "status": row["status"], "pay_state": row["pay_state"], "total": row["total"]}


def apply_status(ref, tx):
    """Terapkan status transaksi Midtrans ke pesanan. Lunas hanya bila nominalnya sama dengan total pesanan.
    Notifikasi bisa datang tidak berurutan, jadi status akhir (lunas, refund, batal, kedaluwarsa) tidak mundur ke pending."""
    state = str(tx.get("transaction_status", ""))
    with db() as c:
        row = c.execute("SELECT * FROM orders WHERE pay_ref=?", (ref,)).fetchone()
        if not row or row["status"] == "refunded":
            return row
        if row["status"] == "paid":
            if state == "refund":
                c.execute("UPDATE orders SET status='refunded', pay_state='refund', refunded=total WHERE code=?", (row["code"],))
            elif state == "partial_refund":
                c.execute("UPDATE orders SET pay_state='partial_refund' WHERE code=?", (row["code"],))
            return c.execute("SELECT * FROM orders WHERE code=?", (row["code"],)).fetchone()
        if state == "pending" and row["pay_state"] not in (None, "", "pending"):
            return row
        if state in PAID_STATES and tx.get("fraud_status", "accept") != "deny":
            try:
                gross = int(float(tx.get("gross_amount", 0)))
            except (TypeError, ValueError):
                gross = 0
            if gross != row["total"]:
                print("midtrans nominal tidak cocok", ref, gross, row["total"], flush=True)
                c.execute("UPDATE orders SET pay_state='mismatch' WHERE code=?", (row["code"],))
            else:
                c.execute("UPDATE orders SET status='paid', pay_method='midtrans', pay_state=?, paid_at=? WHERE code=?",
                          (state, now(), row["code"]))
        elif state:
            c.execute("UPDATE orders SET pay_state=? WHERE code=?", (state, row["code"]))
        return c.execute("SELECT * FROM orders WHERE code=?", (row["code"],)).fetchone()


def method_key(row):
    if row["pay_method"] == "midtrans":
        return "midtrans" if row["pay_env"] == "production" else "midtrans-sandbox"
    if row["pay_method"] == "manual":
        return "manual"
    return "simulasi" if row["pay_method"] else "-"


# ---------- daftar pembayaran (dasbor operator) ----------
QRIS_FEE = float(os.environ.get("QRIS_FEE_PERCENT") or 0.7)  # MDR QRIS Midtrans, persen dari nominal
PAY_STATUSES = ("paid", "partial_refund", "refunded", "pending", "expired", "cancelled", "failed", "unpaid")
DEAD_STATUS = {"expire": "expired", "cancel": "cancelled", "deny": "failed", "failure": "failed", "mismatch": "failed"}


def pay_status(r):
    """Satu status per pesanan untuk daftar pembayaran. unpaid = pesanan dibuat tetapi belum pernah ditagih."""
    if r["status"] == "refunded":
        return "refunded"
    if r["status"] == "paid":
        return "partial_refund" if r["pay_state"] == "partial_refund" else "paid"
    if r["pay_state"] == "pending":
        return "expired" if r["pay_expiry"] and r["pay_expiry"] < now() else "pending"
    return DEAD_STATUS.get(r["pay_state"], "unpaid")


def payment_json(r):
    status = pay_status(r)
    # tagihan Midtrans yang belum lunas belum punya pay_method; metodenya tetap Midtrans
    method = method_key(dict(r, pay_method="midtrans")) if r["pay_ref"] and not r["pay_method"] else method_key(r)
    fee = round(r["total"] * QRIS_FEE / 100) if method.startswith("midtrans") and status in ("paid", "partial_refund", "refunded") else 0
    return {"code": r["code"], "created": r["created"], "paid_at": r["paid_at"], "status": status, "method": method,
            "ref": r["pay_ref"] or "", "env": r["pay_env"] or "", "total": r["total"], "fee": fee, "refunded": r["refunded"],
            "note": r["pay_note"] or "", "expiry": r["pay_expiry"] or "", "contact": r["contact"] or "",
            "print": bool(r["with_print"]), "qr_url": r["pay_qr"] if status == "pending" else ""}


def payments(q):
    """Pembayaran dalam rentang tanggal, terbaru dulu, disaring status, metode, dan teks (kode, referensi, kontak)."""
    frm, to = date_range(q)
    want_status, want_method, text = q.get("status", ""), q.get("method", ""), q.get("q", "").strip().lower()
    if want_status and want_status not in PAY_STATUSES:
        raise ValueError("status tidak dikenal")
    rows = []
    for r in reversed(sales_rows(frm, to)):
        p = payment_json(r)
        if (want_status and p["status"] != want_status) or (want_method and p["method"] != want_method):
            continue
        if text and text not in " ".join((p["code"], p["ref"], p["contact"], p["note"])).lower():
            continue
        rows.append(p)
    done = [p for p in rows if p["status"] in ("paid", "partial_refund", "refunded")]
    waiting = [p for p in rows if p["status"] == "pending"]
    paid, fees, refunded = sum(p["total"] for p in done), sum(p["fee"] for p in done), sum(p["refunded"] for p in done)
    return {"from": frm.isoformat(), "to": to.isoformat(), "count": len(rows),
            "summary": {"paid": {"count": len(done), "amount": paid}, "fees": fees, "refunded": refunded,
                        "net": paid - fees - refunded, "pending": {"count": len(waiting), "amount": sum(p["total"] for p in waiting)}},
            "payments": rows[:500]}


def payments_csv(q):
    out = ["kode,dibuat,dibayar,status,metode,referensi,total,biaya,refund,catatan"]
    for p in payments(q)["payments"]:
        out.append(",".join([p["code"], p["created"], p["paid_at"] or "", p["status"], p["method"], p["ref"],
                             str(p["total"]), str(p["fee"]), str(p["refunded"]), '"%s"' % p["note"].replace('"', "'")]))
    return ("\ufeff" + "\r\n".join(out) + "\r\n").encode("utf-8")


# ---------- rekap penjualan ----------
R_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def date_range(q):
    today = datetime.date.today()
    try:
        to = datetime.date.fromisoformat(q.get("to", "")) if R_DATE.match(q.get("to", "")) else today
        frm = datetime.date.fromisoformat(q.get("from", "")) if R_DATE.match(q.get("from", "")) else to - datetime.timedelta(days=6)
    except ValueError:
        raise ValueError("tanggal tidak sah")
    if frm > to:
        frm, to = to, frm
    if (to - frm).days > 366:
        raise ValueError("rentang paling panjang satu tahun")
    return frm, to


def sales_rows(frm, to):
    with db() as c:
        return c.execute("SELECT * FROM orders WHERE substr(created,1,10) BETWEEN ? AND ? ORDER BY created",
                         (frm.isoformat(), to.isoformat())).fetchall()


def sales(frm, to):
    rows = sales_rows(frm, to)
    days = {}
    d = frm
    while d <= to:
        days[d.isoformat()] = {"date": d.isoformat(), "orders": 0, "paid": 0, "revenue": 0, "photos": 0, "frames": 0}
        d += datetime.timedelta(days=1)
    area, method, hours = {}, {}, [0] * 24
    for r in rows:
        day = days[r["created"][:10]]
        day["orders"] += 1
        if r["status"] != "paid":
            continue
        picked = json.loads(r["areas"])
        day["paid"] += 1
        day["revenue"] += r["total"]
        day["photos"] += len(picked)
        day["frames"] += r["frame"]
        hours[int(r["created"][11:13])] += 1
        for a in picked:
            area[a] = area.get(a, 0) + 1
        m = method.setdefault(method_key(r), {"paid": 0, "revenue": 0})
        m["paid"] += 1
        m["revenue"] += r["total"]
    daylist = list(days.values())
    tot = {k: sum(x[k] for x in daylist) for k in ("orders", "paid", "revenue", "photos", "frames")}
    tot["real_revenue"] = method.get("midtrans", {}).get("revenue", 0)
    return {"from": frm.isoformat(), "to": to.isoformat(), "totals": tot, "days": daylist, "hours": hours,
            "areas": sorted(({"area": k, "photos": v} for k, v in area.items()), key=lambda x: -x["photos"]),
            "methods": method}


def sales_csv(frm, to):
    out = ["kode,dibuat,dibayar,status,metode,area,jumlah_foto,cetak,bingkai,total"]
    for r in sales_rows(frm, to):
        picked = json.loads(r["areas"])
        out.append(",".join([r["code"], r["created"], r["paid_at"] or "", r["status"], method_key(r),
                             '"%s"' % " ".join(picked), str(len(picked)), "ya" if r["with_print"] else "tidak",
                             "ya" if r["frame"] else "tidak", str(r["total"])]))
    return ("﻿" + "\r\n".join(out) + "\r\n").encode("utf-8")  # BOM supaya Excel membaca UTF-8


def db():
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


with db() as _c:
    _c.execute("PRAGMA journal_mode=WAL")  # pembaca tidak menunggu penulis; tersimpan di berkas, cukup sekali
    _c.execute(
        "CREATE TABLE IF NOT EXISTS orders ("
        "code TEXT PRIMARY KEY, created TEXT NOT NULL, status TEXT NOT NULL, total INTEGER NOT NULL,"
        "areas TEXT NOT NULL, contact TEXT, frame INTEGER NOT NULL DEFAULT 0,"
        "pay_method TEXT, paid_at TEXT)"
    )
    # kolom pembayaran Midtrans, ditambahkan ke basis data lama bila belum ada
    _have = {r[1] for r in _c.execute("PRAGMA table_info(orders)")}
    for _col in ("pay_ref", "pay_env", "pay_state", "pay_qr", "pay_expiry"):
        if _col not in _have:
            _c.execute("ALTER TABLE orders ADD COLUMN %s TEXT" % _col)
    if "pay_note" not in _have:  # alasan batal atau referensi bank saat ditandai lunas manual
        _c.execute("ALTER TABLE orders ADD COLUMN pay_note TEXT")
    if "refunded" not in _have:  # rupiah yang sudah dikembalikan lewat refund Midtrans
        _c.execute("ALTER TABLE orders ADD COLUMN refunded INTEGER NOT NULL DEFAULT 0")
    if "with_print" not in _have:  # 0 = softcopy saja, tidak masuk antrean cetak
        _c.execute("ALTER TABLE orders ADD COLUMN with_print INTEGER NOT NULL DEFAULT 1")
    _c.execute("CREATE INDEX IF NOT EXISTS orders_pay_ref ON orders(pay_ref)")
    # jejak setiap pertukaran dengan Midtrans, untuk menelusuri webhook yang gagal atau datang tidak berurutan
    _c.execute("CREATE TABLE IF NOT EXISTS pay_events (id INTEGER PRIMARY KEY, at TEXT NOT NULL, ref TEXT,"
               " source TEXT NOT NULL, state TEXT, code TEXT, body TEXT)")
    # antrean cetak: queued -> printing -> done / error / expired. Cetak ulang = baris baru.
    _c.execute("CREATE TABLE IF NOT EXISTS prints (id INTEGER PRIMARY KEY, code TEXT NOT NULL, area TEXT NOT NULL,"
               " state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, message TEXT)")
    _c.execute("CREATE INDEX IF NOT EXISTS prints_state ON prints(state, id)")
    _c.execute("CREATE INDEX IF NOT EXISTS prints_code ON prints(code)")
    # bantuan petugas: waiting -> accepted -> handling -> done. context = keadaan pesanan, kamera, printer saat diminta
    _c.execute("CREATE TABLE IF NOT EXISTS help (id INTEGER PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL,"
               " booth TEXT NOT NULL, category TEXT NOT NULL, screen TEXT, code TEXT, status TEXT NOT NULL,"
               " staff TEXT, context TEXT)")
    # siapa melakukan apa dan kapan: tindakan bantuan (target help:<id>) dan muat ulang kiosk (target kiosk:<booth>)
    _c.execute("CREATE TABLE IF NOT EXISTS ops_log (id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL,"
               " action TEXT NOT NULL, target TEXT NOT NULL, note TEXT)")
    _c.execute("CREATE INDEX IF NOT EXISTS ops_log_target ON ops_log(target)")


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


# ---------- printer ----------
def print_alive():
    # agen bertanya tiap 3 detik; diam lebih dari 20 detik berarti agen mati
    return time.time() - PRINT_STATUS["seen"] < 20


def print_queue(c, code, area):
    t = time.time()
    c.execute("INSERT INTO prints(code, area, state, created, updated) VALUES(?,?,'queued',?,?)", (code, area, t, t))


def print_claim():
    """Rapikan tugas lama, lalu ambil tugas tertua yang menunggu dan tandai sedang dicetak."""
    t = time.time()
    with LOCK, db() as c:
        c.execute("UPDATE prints SET state='expired', updated=?, message='terlalu lama menunggu printer'"
                  " WHERE state='queued' AND created<?", (t, t - PRINT_MAX_AGE))
        c.execute("UPDATE prints SET state='error', updated=?, message='agen printer tidak melapor'"
                  " WHERE state='printing' AND updated<?", (t, t - PRINT_STUCK))
        row = c.execute("SELECT * FROM prints WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
        if not row:
            return None
        c.execute("UPDATE prints SET state='printing', updated=? WHERE id=?", (t, row["id"]))
    return {"id": row["id"], "code": row["code"], "area": row["area"],
            "url": "/api/orders/%s/photo/%s.jpg" % (row["code"], row["area"])}


def print_json(code):
    """Status cetak terakhir pesanan, posisinya di antrean, dan apakah printer siap."""
    with db() as c:
        row = c.execute("SELECT * FROM prints WHERE code=? ORDER BY id DESC LIMIT 1", (code,)).fetchone()
        ahead = c.execute("SELECT COUNT(*) FROM prints WHERE state IN ('queued','printing') AND id<?",
                          (row["id"],)).fetchone()[0] if row and row["state"] == "queued" else 0
    return {"state": row["state"] if row else "none", "message": (row["message"] or "") if row else "",
            "ahead": ahead, "printer": print_alive() and PRINT_STATUS["state"] == "ok"}


def print_summary():
    with db() as c:
        counts = dict(c.execute("SELECT state, COUNT(*) FROM prints WHERE created>? GROUP BY state",
                                (time.time() - 86400,)).fetchall())
        last = c.execute("SELECT code, message FROM prints WHERE state='error' ORDER BY id DESC LIMIT 1").fetchone()
    s = {k: v for k, v in PRINT_STATUS.items() if k != "seen"}
    return dict(s, alive=print_alive(), counts=counts, last_error=dict(last) if last else None)


# ---------- bantuan petugas dan denyut kiosk ----------
BOOTH_ID = (os.environ.get("BOOTH_ID") or "Booth 01").strip()[:40]
R_BOOTH = re.compile(r"^[A-Za-z0-9 _.-]{1,40}$")
R_CODE = re.compile(r"^[A-Z2-9]{8}$")
HELP_CATS = {"screen": "Layar tidak merespons", "payment": "Masalah pembayaran", "photo": "Masalah foto / AI",
             "print": "Masalah cetak"}
HELP_MOVES = {"accept": (("waiting",), "accepted"), "handle": (("waiting", "accepted"), "handling"),
              "resolve": (("waiting", "accepted", "handling"), "done")}
HELP_RECENT = []  # waktu permintaan baru, untuk membatasi banjir permintaan dari jaringan booth
KIOSKS = {}  # booth -> denyut terakhir: at, screen, code, reload
KIOSK_DEAD = 30  # kiosk berdenyut tiap 10 detik; diam lebih dari ini = tidak merespons


def ops_log(c, actor, action, target, note=""):
    c.execute("INSERT INTO ops_log(at, actor, action, target, note) VALUES(?,?,?,?,?)",
              (now(), actor[:40], action, target, note[:300]))


def help_context(code):
    """Keadaan yang dicatat server sendiri saat tamu meminta bantuan, supaya petugas tidak perlu bertanya."""
    ctx = {"camera": cam_status(), "printer": {k: v for k, v in PRINT_STATUS.items() if k != "seen"}}
    ctx["printer"]["alive"] = print_alive()
    if code:
        with db() as c:
            r = c.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
        if r:
            ctx["order"] = {"code": code, "status": r["status"], "pay_state": r["pay_state"] or "",
                            "pay_ref": r["pay_ref"] or "", "total": r["total"], "print": bool(r["with_print"])}
            ctx["print_job"] = print_json(code)
    return ctx


def help_json(r, log=None):
    j = {"id": r["id"], "created": r["created"], "updated": r["updated"], "booth": r["booth"], "category": r["category"],
         "label": HELP_CATS[r["category"]], "screen": r["screen"] or "", "code": r["code"] or "", "status": r["status"],
         "staff": r["staff"] or ""}
    if log is not None:
        j["context"] = json.loads(r["context"] or "{}")
        j["log"] = log
    return j


def help_list(status):
    where = {"open": "status!='done'", "done": "status='done'", "all": "1"}.get(status)
    if not where:
        raise ValueError("status harus open, done, atau all")
    with db() as c:
        rows = c.execute("SELECT * FROM help WHERE %s ORDER BY id DESC LIMIT 100" % where).fetchall()
        logs = {}
        for x in c.execute("SELECT * FROM ops_log WHERE target IN (%s) ORDER BY id"
                           % ",".join("?" * len(rows)), ["help:%d" % r["id"] for r in rows]) if rows else []:
            logs.setdefault(x["target"], []).append({"at": x["at"], "actor": x["actor"], "action": x["action"],
                                                     "note": x["note"] or ""})
    return [help_json(r, logs.get("help:%d" % r["id"], [])) for r in rows]


def kiosks():
    t = time.time()
    return [{"booth": b, "age": int(t - k["at"]), "alive": t - k["at"] < KIOSK_DEAD, "screen": k["screen"],
             "code": k["code"], "reload": k["reload"]} for b, k in sorted(KIOSKS.items())]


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
        "pay_method": row["pay_method"], "pay_state": row["pay_state"], "photos": photos, "print": bool(row["with_print"]),
    }


def admin_summary():
    """Ringkasan untuk dasbor operator: angka hari ini, pesanan per jam, 25 pesanan terakhir, status sistem."""
    today = datetime.date.today().isoformat()
    with db() as c:
        rows = c.execute("SELECT * FROM orders ORDER BY created DESC LIMIT 400").fetchall()
        total_paid = c.execute("SELECT COUNT(*), COALESCE(SUM(total),0) FROM orders WHERE status='paid'").fetchone()
    day = [r for r in rows if r["created"].startswith(today)]
    paid = [r for r in day if r["status"] == "paid"]
    hours = [0] * 24
    for r in paid:
        hours[int(r["created"][11:13])] += 1
    cfg, pay = cam_load(), pay_load()
    return {
        "date": today, "now": now(),
        "today": {"orders": len(day), "paid": len(paid), "pending": len(day) - len(paid),
                  "revenue": sum(r["total"] for r in paid), "photos": sum(len(json.loads(r["areas"])) for r in paid),
                  "frames": sum(1 for r in paid if r["frame"])},
        "all_time": {"paid": total_paid[0], "revenue": total_paid[1]},
        "hours": hours,
        "orders": [{"code": r["code"], "created": r["created"], "status": r["status"], "total": r["total"],
                    "areas": json.loads(r["areas"]), "frame": bool(r["frame"]), "contact": bool(r["contact"]), "print": bool(r["with_print"]),
                    "method": method_key(r), "pay_state": r["pay_state"],
                    "qr_url": r["pay_qr"] if r["pay_env"] == "sandbox" and r["status"] != "paid" else ""} for r in rows[:25]],
        "system": {"camera": dict(cam_status(), source=cfg["source"]), "ai": {"on": bool(KEY), "used": used(), "limit": DAILY_LIMIT},
                   "payment": {"mode": pay["mode"], "env": pay["env"], "ready": bool(pay["server_key"])},
                   "captures": len(cap_list(10000)), "printer": print_summary()},
    }


R_ORDER = re.compile(r"^/api/orders/([A-Z2-9]{8})$")
R_PAY = re.compile(r"^/api/orders/([A-Z2-9]{8})/pay$")
R_CHARGE = re.compile(r"^/api/orders/([A-Z2-9]{8})/charge$")
R_STATUS = re.compile(r"^/api/orders/([A-Z2-9]{8})/status$")
R_CANCEL = re.compile(r"^/api/orders/([A-Z2-9]{8})/cancel$")
R_REFUND = re.compile(r"^/api/admin/orders/([A-Z2-9]{8})/refund$")
R_PHOTOS = re.compile(r"^/api/orders/([A-Z2-9]{8})/photos$")
R_PHOTO = re.compile(r"^/api/orders/([A-Z2-9]{8})/photo/([a-z0-9]+)\.jpg$")
R_QUIET = re.compile(r"^/api/(health|camera|camera/agent|captures|print/next|print/status|kiosk/beat|help/\d+|admin/help|admin/kiosks"
                     r"|orders/[A-Z2-9]{8}/(status|print))/?$")
R_HELP = re.compile(r"^/api/help/(\d+)$")
R_ADMIN_HELP = re.compile(r"^/api/admin/help/(\d+)$")
R_KIOSK_RELOAD = re.compile(r"^/api/admin/kiosks/(.+)/reload$")
R_CAP = re.compile(r"^/api/captures/(\d{13})\.jpg$")
R_PRINT = re.compile(r"^/api/orders/([A-Z2-9]{8})/print$")
R_PRINT_DONE = re.compile(r"^/api/print/(\d+)$")
R_REPRINT = re.compile(r"^/api/admin/orders/([A-Z2-9]{8})/print$")
R_ADMIN_ACT = re.compile(r"^/api/admin/orders/([A-Z2-9]{8})/(cancel|mark-paid)$")
R_MIDTRANS = re.compile(r"^/api/admin/orders/([A-Z2-9]{8})/midtrans$")
OPENAPI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "openapi.json")


class H(BaseHTTPRequestHandler):
    server_version = "wedb-api/2"
    protocol_version = "HTTP/1.1"  # nginx memakai ulang koneksi (upstream keepalive), tidak membuka TCP baru per permintaan
    timeout = 120  # benang untuk koneksi yang menganggur ditutup; nginx sendiri melepasnya setelah 60 detik
    disable_nagle_algorithm = True  # header dan badan terkirim terpisah: tanpa ini keep-alive tertahan delayed ACK 40 ms

    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        if self.command != "GET":  # POST bisa dijawab sebelum badannya terbaca: jangan pakai ulang koneksinya
            self.send_header("Connection", "close")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def send_csv(self, data, name):
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % name)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > MAX_BYTES:
            raise ValueError("ukuran permintaan tidak sah")
        return json.loads(self.rfile.read(n)) if n else {}  # kiosk memanggil /cancel tanpa badan

    def get_order(self, code):
        with db() as c:
            return c.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()

    def admin(self):
        """True bila PIN admin benar; kalau tidak, jawaban galat sudah dikirim."""
        if not ADMIN_PIN:
            self.send(503, {"error": "ADMIN_PIN belum diisi di .env"})
            return False
        t = time.time()
        with LOCK:
            PIN_FAILS[:] = [x for x in PIN_FAILS if t - x < 300]
            if len(PIN_FAILS) >= 8:
                self.send(429, {"error": "terlalu banyak PIN salah, coba lagi 5 menit lagi"})
                return False
            if not hmac.compare_digest(self.headers.get("X-Admin-Pin", "").encode(), ADMIN_PIN.encode()):
                PIN_FAILS.append(t)
                self.send(401, {"error": "PIN salah"})
                return False
        return True

    def agent(self):
        if not CAMERA_TOKEN:
            self.send(503, {"error": "CAMERA_TOKEN belum diisi di .env"})
            return False
        if not hmac.compare_digest(self.headers.get("X-Camera-Token", "").encode(), CAMERA_TOKEN.encode()):
            self.send(401, {"error": "token kamera salah"})
            return False
        return True

    def add_capture(self):
        if not self.agent():
            return
        cfg = cam_load()
        if cfg["source"] != "rtsp":
            return self.send(409, {"error": "sumber kamera bukan rtsp"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BYTES:
            return self.send(400, {"error": "ukuran frame tidak sah"})
        jpeg = self.rfile.read(n)
        if jpeg[:3] != b"\xff\xd8\xff":
            return self.send(400, {"error": "frame harus JPEG"})
        with LOCK:
            cid = "%013d" % int(time.time() * 1000)
            tmp = os.path.join(CAP_DIR, cid + ".tmp")
            with open(tmp, "wb") as f:
                f.write(jpeg)
            os.replace(tmp, os.path.join(CAP_DIR, cid + ".jpg"))
            cap_prune(cfg["keep"])
            CAM_STATUS.update(state="ok", message="", at=time.time(), last_frame=time.time())
        self.send(201, {"id": cid})

    # ---------- GET ----------
    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        if path == "/api/health":
            return self.send(200, {"ok": True, "ai": bool(KEY), "used": used(), "limit": DAILY_LIMIT,
                                   "model": MODEL, "payment": pay_load()["mode"],
                                   "printer": print_alive() and PRINT_STATUS["state"] == "ok", "booth": BOOTH_ID,
                                   "prices": {"print": PRICE_PRINT, "soft": PRICE_SOFT}})
        if path == "/api/camera":
            cfg = cam_load()
            return self.send(200, dict(cam_status(), source=cfg["source"], interval=cfg["interval"]))
        if path == "/api/camera/settings":
            if not self.admin():
                return
            cfg = cam_load()
            return self.send(200, {"settings": cfg, "status": cam_status(), "agent_ready": bool(CAMERA_TOKEN)})
        if path == "/api/admin/summary":
            return self.send(200, admin_summary()) if self.admin() else None
        m = R_HELP.match(path)
        if m:
            with db() as c:
                r = c.execute("SELECT * FROM help WHERE id=?", (int(m.group(1)),)).fetchone()
            return self.send(200, help_json(r)) if r else self.send(404, {"error": "permintaan tidak ditemukan"})
        if path == "/api/admin/help":
            if not self.admin():
                return
            q = dict(urllib.parse.parse_qsl(self.path.partition("?")[2]))
            try:
                return self.send(200, {"items": help_list(q.get("status") or "open"), "kiosks": kiosks()})
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if path == "/api/admin/kiosks":
            return self.send(200, {"items": kiosks()}) if self.admin() else None
        if path in ("/api/admin/sales", "/api/admin/sales.csv"):
            if not self.admin():
                return
            q = dict(urllib.parse.parse_qsl(self.path.partition("?")[2]))
            try:
                frm, to = date_range(q)
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            if path.endswith(".csv"):
                return self.send_csv(sales_csv(frm, to), "penjualan-%s-%s.csv" % (frm, to))
            return self.send(200, sales(frm, to))
        if path in ("/api/admin/payments", "/api/admin/payments.csv"):
            if not self.admin():
                return
            q = dict(urllib.parse.parse_qsl(self.path.partition("?")[2]))
            try:
                if path.endswith(".csv"):
                    return self.send_csv(payments_csv(q), "pembayaran.csv")
                return self.send(200, payments(q))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        m = R_MIDTRANS.match(path)
        if m:
            return self.admin_midtrans(m.group(1)) if self.admin() else None
        if path == "/api/openapi.json":
            with open(OPENAPI, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            return self.wfile.write(data)
        if path == "/api/payment/settings":
            return self.send(200, {"settings": pay_public(pay_load())}) if self.admin() else None
        if path == "/api/payment/events":
            if not self.admin():
                return
            with db() as c:
                rows = c.execute("SELECT at, ref, source, state, code FROM pay_events ORDER BY id DESC LIMIT 50").fetchall()
            return self.send(200, {"events": [dict(r) for r in rows]})
        m = R_STATUS.match(path)
        if m:
            return self.order_status(m.group(1))
        if path == "/api/camera/agent":
            if not self.agent():
                return
            CAM_STATUS["seen"] = time.time()
            return self.send(200, cam_load())
        if path == "/api/print/next":
            if not self.agent():
                return
            PRINT_STATUS["seen"] = time.time()
            return self.send(200, {"job": print_claim()})
        m = R_PRINT.match(path)
        if m:
            return self.send(200, print_json(m.group(1))) if self.get_order(m.group(1)) else self.send(404, {"error": "pesanan tidak ditemukan"})
        if path == "/api/captures":
            return self.send(200, {"items": [{"id": i, "t": int(i) // 1000} for i in cap_list()]})
        m = R_CAP.match(path)
        if m:
            f = os.path.join(CAP_DIR, m.group(1) + ".jpg")
            if not os.path.exists(f):
                return self.send(404, {"error": "frame tidak ditemukan"})
            data = open(f, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, no-store")
            self.end_headers()
            return self.wfile.write(data)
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
        if path == "/api/captures":  # badan JPEG mentah, bukan JSON
            return self.add_capture()
        try:
            req = self.body()
        except Exception:
            return self.send(400, {"error": "format permintaan salah"})
        if path == "/api/camera/settings":
            if not self.admin():
                return
            try:
                cfg = cam_validate(req, cam_load())
            except (ValueError, TypeError) as e:
                return self.send(400, {"error": str(e)})
            cam_save(cfg)
            if cfg["source"] != "rtsp":
                CAM_STATUS.update(state="idle", message="")
            return self.send(200, {"settings": cfg, "status": cam_status(), "agent_ready": bool(CAMERA_TOKEN)})
        if path == "/api/camera/status":
            if not self.agent():
                return
            state = str(req.get("state", ""))
            if state in ("idle", "connecting", "ok", "error"):
                CAM_STATUS.update(state=state, message=str(req.get("message", ""))[:300], at=time.time())
            return self.send(200, {"ok": True})
        if path == "/api/print/status":
            if not self.agent():
                return
            if req.get("state") in ("ok", "error"):
                PRINT_STATUS.update(state=req["state"], message=str(req.get("message", ""))[:300],
                                    printer=str(req.get("printer", ""))[:120], os=str(req.get("os", ""))[:40])
            PRINT_STATUS["seen"] = time.time()
            return self.send(200, {"ok": True})
        m = R_PRINT_DONE.match(path)
        if m:
            if not self.agent():
                return
            ok = bool(req.get("ok"))
            with db() as c:
                c.execute("UPDATE prints SET state=?, updated=?, message=? WHERE id=? AND state='printing'",
                          ("done" if ok else "error", time.time(), "" if ok else str(req.get("message", ""))[:300], int(m.group(1))))
            return self.send(200, {"ok": True})
        m = R_REPRINT.match(path)
        if m:
            return self.reprint(m.group(1)) if self.admin() else None
        if path == "/api/payment/notify":
            return self.notify(req)
        if path == "/api/payment/settings":
            if not self.admin():
                return
            try:
                cfg = pay_validate(req, pay_load())
            except (ValueError, TypeError) as e:
                return self.send(400, {"error": str(e)})
            pay_save(cfg)
            return self.send(200, {"settings": pay_public(pay_load())})
        if path == "/api/payment/reset":
            if not self.admin():
                return
            if os.path.exists(PAY_FILE):
                os.remove(PAY_FILE)
            return self.send(200, {"settings": pay_public(pay_load())})
        if path == "/api/payment/test":
            return self.pay_test() if self.admin() else None
        m = R_CHARGE.match(path)
        if m:
            return self.charge(m.group(1))
        m = R_CANCEL.match(path)
        if m:
            return self.cancel(m.group(1))
        m = R_ADMIN_ACT.match(path)
        if m:
            if not self.admin():
                return
            return (self.admin_cancel if m.group(2) == "cancel" else self.mark_paid)(m.group(1), req)
        m = R_REFUND.match(path)
        if m:
            return self.refund(m.group(1), req) if self.admin() else None
        if path == "/api/blend":
            return self.blend(req)
        if path == "/api/help":
            return self.help_create(req)
        m = R_ADMIN_HELP.match(path)
        if m:
            return self.help_move(int(m.group(1)), req) if self.admin() else None
        if path == "/api/kiosk/beat":
            booth = str(req.get("booth") or BOOTH_ID)
            if not R_BOOTH.match(booth):
                return self.send(400, {"error": "nama booth tidak sah"})
            code = str(req.get("code") or "")
            with LOCK:
                k = KIOSKS.setdefault(booth, {"reload": False})
                reload, k["reload"] = k["reload"], False
                k.update(at=time.time(), screen=str(req.get("screen") or "")[:20], code=code if R_CODE.match(code) else "")
            return self.send(200, {"reload": reload})
        m = R_KIOSK_RELOAD.match(urllib.parse.unquote(path))
        if m:
            if not self.admin():
                return
            booth = m.group(1)
            if booth not in KIOSKS:
                return self.send(404, {"error": "kiosk belum pernah berdenyut"})
            KIOSKS[booth]["reload"] = True
            with db() as c:
                ops_log(c, str(req.get("staff") or "operator"), "muat ulang", "kiosk:" + booth)
            return self.send(200, {"items": kiosks()})
        if path == "/api/orders":
            return self.create_order(req)
        m = R_PAY.match(path)
        if m:
            return self.pay(m.group(1), req)
        m = R_PHOTOS.match(path)
        if m:
            return self.add_photo(m.group(1), req)
        self.send(404, {"error": "tidak ditemukan"})

    def help_create(self, req):
        cat = req.get("category")
        if cat not in HELP_CATS:
            return self.send(400, {"error": "kategori bantuan tidak dikenal"})
        booth, code = str(req.get("booth") or BOOTH_ID), str(req.get("code") or "")
        if not R_BOOTH.match(booth):
            return self.send(400, {"error": "nama booth tidak sah"})
        code = code if R_CODE.match(code) else ""
        t = time.time()
        with LOCK, db() as c:
            # satu permintaan terbuka per booth dan kategori: tamu yang menekan lagi mendapat permintaan yang sama
            r = c.execute("SELECT * FROM help WHERE booth=? AND category=? AND status!='done' ORDER BY id DESC LIMIT 1",
                          (booth, cat)).fetchone()
            if r:
                return self.send(200, help_json(r))
            HELP_RECENT[:] = [x for x in HELP_RECENT if t - x < 600]
            if len(HELP_RECENT) >= 30:
                return self.send(429, {"error": "terlalu banyak permintaan bantuan"})
            HELP_RECENT.append(t)
            ts = now()
            hid = c.execute("INSERT INTO help(created, updated, booth, category, screen, code, status, context)"
                            " VALUES(?,?,?,?,?,?,'waiting',?)", (ts, ts, booth, cat, str(req.get("screen") or "")[:20],
                                                                 code, json.dumps(help_context(code)))).lastrowid
            ops_log(c, "kiosk", "diminta", "help:%d" % hid, HELP_CATS[cat])
            r = c.execute("SELECT * FROM help WHERE id=?", (hid,)).fetchone()
        self.send(201, help_json(r))

    def help_move(self, hid, req):
        move, staff = HELP_MOVES.get(req.get("action")), str(req.get("staff") or "").strip()
        if not move:
            return self.send(400, {"error": "aksi harus accept, handle, atau resolve"})
        if not staff:
            return self.send(400, {"error": "isi nama petugas"})
        with LOCK, db() as c:
            r = c.execute("SELECT * FROM help WHERE id=?", (hid,)).fetchone()
            if not r:
                return self.send(404, {"error": "permintaan tidak ditemukan"})
            if r["status"] not in move[0]:
                return self.send(409, {"error": "permintaan sudah berstatus " + r["status"]})
            c.execute("UPDATE help SET status=?, staff=?, updated=? WHERE id=?", (move[1], staff[:40], now(), hid))
            ops_log(c, staff, move[1], "help:%d" % hid, str(req.get("note") or ""))
        self.send(200, {"items": help_list("open")})

    def create_order(self, req):
        picked = req.get("areas")
        valid = areas()
        if not isinstance(picked, list) or len(set(picked)) != len(picked) or any(a not in valid for a in picked):
            return self.send(400, {"error": "daftar area tidak sah"})
        frame = bool(req.get("frame"))
        printed = req.get("print", True) is not False
        contact = str(req.get("contact") or "")[:120]
        total = price(len(picked), frame) if picked else (PRICE_PRINT if printed else PRICE_SOFT)
        code = new_code()
        with db() as c:
            c.execute("INSERT INTO orders(code,created,status,total,areas,contact,frame,with_print) VALUES(?,?,?,?,?,?,?,?)",
                      (code, now(), "pending", total, json.dumps(picked), contact, int(frame), int(printed)))
        self.send(201, order_json(self.get_order(code)))

    def pay(self, code, req):
        """Pelunasan simulasi. Ditolak bila mode pembayaran Midtrans aktif."""
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if pay_load()["mode"] != "simulasi" or req.get("method") != "dummy":
            return self.send(400, {"error": "pembayaran simulasi tidak aktif"})
        if row["status"] != "paid":
            with db() as c:
                c.execute("UPDATE orders SET status='paid', pay_method='simulasi', paid_at=? WHERE code=?", (now(), code))
        self.send(200, order_json(self.get_order(code)))

    def charge(self, code):
        """Buat tagihan QRIS Midtrans. order_id Midtrans = kode + waktu, karena Midtrans menolak order_id yang sama dua kali."""
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if row["status"] == "paid":
            return self.send(409, {"error": "pesanan sudah lunas"})
        cfg = pay_load()
        if cfg["mode"] != "midtrans":
            return self.send(200, {"provider": "simulasi", "total": row["total"]})
        if row["pay_ref"] and row["pay_state"] == "pending" and row["pay_env"] == cfg["env"]:
            mt_cancel(cfg, row["pay_ref"])  # QR lama tidak boleh tetap bisa dibayar
        ref = "%s-%d" % (code, time.time())
        n = max(1, len(json.loads(row["areas"])))
        body = {"payment_type": "qris", "transaction_details": {"order_id": ref, "gross_amount": row["total"]},
                "item_details": [{"id": "foto-4r", "name": "Foto 4R + softcopy x%d%s" % (n, " + bingkai" if row["frame"] else ""),
                                  "price": row["total"], "quantity": 1}],  # jumlah item harus sama dengan gross_amount
                "qris": {"acquirer": "gopay"},
                "custom_expiry": {"expiry_duration": cfg["expiry"], "unit": "minute"}}
        # URL webhook per server menggantikan URL di dashboard, jadi beberapa server bisa berbagi satu akun Midtrans
        hdr = {"X-Override-Notification": cfg["notify_url"]} if cfg["notify_url"] else None
        try:
            st, j = midtrans(cfg, "POST", "/v2/charge", body, headers=hdr)
        except Exception as e:  # jaringan putus, DNS, timeout
            print("midtrans charge error", repr(e), flush=True)
            return self.send(502, {"error": "Midtrans tidak bisa dihubungi"})
        qr = j.get("qr_string")
        # URL gambar QR dari Midtrans: di sandbox, URL ini ditempel ke simulator QRIS untuk "membayar"
        qr_url = next((x.get("url") for x in j.get("actions") or [] if x.get("name") == "generate-qr-code"), "")
        pay_log(ref, "charge", j)
        if st >= 300 or str(j.get("status_code")) != "201" or not qr:
            print("midtrans charge ditolak", st, json.dumps(j)[:400], flush=True)
            return self.send(502, {"error": "Midtrans menolak tagihan: %s" % (j.get("status_message") or st)})
        expiry = (datetime.datetime.now() + datetime.timedelta(minutes=cfg["expiry"])).isoformat(timespec="seconds")
        with db() as c:
            c.execute("UPDATE orders SET pay_ref=?, pay_env=?, pay_state='pending', pay_qr=?, pay_expiry=? WHERE code=?",
                      (ref, cfg["env"], qr_url, expiry, code))
        self.send(200, {"provider": "midtrans", "env": cfg["env"], "qr_string": qr, "total": row["total"],
                        "expires_in": cfg["expiry"] * 60, "qr_url": qr_url if cfg["env"] == "sandbox" else ""})

    def order_status(self, code):
        """Status untuk kiosk yang menunggu. Kiosk di LAN tidak menerima webhook, jadi tiap tanya ikut mengecek Midtrans."""
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        self.send(200, status_json(mt_sync(row, pay_load())))

    def notify(self, req):
        """Webhook Midtrans. Tanda tangan = SHA512(order_id + status_code + gross_amount + signature secret key,
        atau server key bila signature key belum diisi). Isi webhook tidak dipercaya: Get Status yang menentukan,
        karena Midtrans bisa mengulang atau mengirim notifikasi tidak berurutan."""
        cfg = pay_load()
        ref = str(req.get("order_id", ""))
        raw = ref + str(req.get("status_code", "")) + str(req.get("gross_amount", "")) + (cfg["signature_key"] or cfg["server_key"])
        sig = hashlib.sha512(raw.encode()).hexdigest()
        if not cfg["server_key"] or not hmac.compare_digest(sig, str(req.get("signature_key", "")).lower()):
            print("midtrans webhook tanda tangan salah", ref, flush=True)
            return self.send(403, {"error": "tanda tangan notifikasi tidak cocok"})
        pay_log(ref, "notify", req)
        with db() as c:
            known = c.execute("SELECT 1 FROM orders WHERE pay_ref=?", (ref,)).fetchone()
        if not known:  # misalnya "Test notification" dari dashboard: jawab 200 supaya Midtrans tidak mengulang
            return self.send(200, {"ok": False, "message": "order_id tidak dikenal"})
        # Midtrans menunggu 15 detik, jadi batas 8 detik. Gagal = 502, Midtrans mengirim ulang nanti.
        tx = mt_status(cfg, ref, timeout=8)
        if not tx:
            return self.send(502, {"error": "Get Status Midtrans gagal, kirim ulang nanti"})
        row = apply_status(ref, tx)
        self.send(200, {"ok": True, "status": row["status"], "pay_state": row["pay_state"]})

    def cancel(self, code):
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        self.send(200, status_json(row if row["status"] == "paid" else end_pending(row)))

    def refund(self, code, req):
        """Refund penuh atau sebagian. refund_key memuat jumlah kumulatif setelah refund ini, jadi permintaan yang
        diulang ditolak Midtrans sebagai duplikat dan dana tidak keluar dua kali."""
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if row["status"] != "paid" or row["pay_method"] != "midtrans":
            return self.send(409, {"error": "hanya pesanan Midtrans yang lunas yang bisa direfund"})
        cfg = pay_load()
        if cfg["env"] != row["pay_env"] or not cfg["server_key"]:
            return self.send(409, {"error": "pesanan dibayar di lingkungan %s, pengaturan sekarang %s" % (row["pay_env"], cfg["env"])})
        left = row["total"] - row["refunded"]
        try:
            amount = left if req.get("amount") in (None, "") else int(req["amount"])
        except (TypeError, ValueError):
            amount = 0
        if not 1 <= amount <= left:
            return self.send(400, {"error": "jumlah refund harus Rp1 sampai Rp" + format(left, ",").replace(",", ".")})
        after = row["refunded"] + amount
        body = {"refund_key": "%s-r%d" % (re.sub(r"[^A-Za-z0-9_-]", "", row["pay_ref"]), after), "amount": amount,
                "reason": str(req.get("reason") or "refund operator")[:255]}
        try:
            st, j = midtrans(cfg, "POST", "/v2/%s/refund" % urllib.parse.quote(row["pay_ref"]), body)
        except Exception as e:
            print("midtrans refund error", repr(e), flush=True)
            return self.send(502, {"error": "Midtrans tidak bisa dihubungi"})
        pay_log(row["pay_ref"], "refund", j)
        if str(j.get("status_code")) != "200":
            return self.send(502, {"error": "Midtrans menolak refund: %s" % (j.get("status_message") or st)})
        full = after >= row["total"]
        with db() as c:
            c.execute("UPDATE orders SET refunded=?, status=?, pay_state=? WHERE code=?",
                      (after, "refunded" if full else "paid", "refund" if full else "partial_refund", code))
        self.send(200, order_json(self.get_order(code)))

    def admin_cancel(self, code, req):
        """Batalkan QR yang menunggu, misalnya tamu pergi. Pesanan tetap ada; kiosk menawarkan QR baru."""
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if row["status"] != "pending":
            return self.send(409, {"error": "pesanan sudah lunas atau direfund"})
        if end_pending(row)["status"] == "pending":
            with db() as c:
                c.execute("UPDATE orders SET pay_state='cancel', pay_note=? WHERE code=?",
                          ("Dibatalkan: " + (str(req.get("reason") or "").strip()[:120] or "oleh operator"), code))
        self.send(200, payment_json(self.get_order(code)))

    def mark_paid(self, code, req):
        """Tandai lunas untuk pembayaran yang berhasil di aplikasi bank tetapi tidak pernah tercatat. QR Midtrans yang
        masih menunggu dibatalkan dulu, supaya tidak bisa dibayar kedua kali."""
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if row["status"] != "pending":
            return self.send(409, {"error": "pesanan sudah lunas atau direfund"})
        ref = str(req.get("reference") or "").strip()[:80]
        if not ref:
            return self.send(400, {"error": "isi referensi dari aplikasi bank atau e-wallet"})
        if end_pending(row)["status"] == "pending":
            with db() as c:
                c.execute("UPDATE orders SET status='paid', pay_method='manual', paid_at=?, pay_note=? WHERE code=?",
                          (now(), "Ditandai lunas: " + ref, code))
            pay_log(row["pay_ref"] or code, "manual", {"transaction_status": "manual", "reference": ref})
        self.send(200, payment_json(self.get_order(code)))

    def admin_midtrans(self, code):
        """Transaksi pesanan ini menurut Midtrans (Get Status). Status pesanan ikut disamakan."""
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if not row["pay_ref"]:
            return self.send(404, {"error": "pesanan ini belum pernah ditagih lewat Midtrans"})
        cfg = pay_load()
        if not cfg["server_key"] or cfg["env"] != row["pay_env"]:
            return self.send(409, {"error": "tagihan dibuat di Midtrans %s, server key sekarang %s" % (row["pay_env"], cfg["env"])})
        j = mt_status(cfg, row["pay_ref"])
        if not j:
            return self.send(502, {"error": "Midtrans tidak mengenal transaksi ini atau tidak bisa dihubungi"})
        if j.get("transaction_status") != row["pay_state"]:
            pay_log(row["pay_ref"], "status", j)
            row = apply_status(row["pay_ref"], j) or row
        self.send(200, {"midtrans": {"order_id": j.get("order_id"), "status": j.get("transaction_status"),
                                     "amount": int(float(j.get("gross_amount") or 0)), "payment_type": j.get("payment_type"),
                                     "issuer": j.get("issuer"), "acquirer": j.get("acquirer"), "time": j.get("transaction_time"),
                                     "settled_at": j.get("settlement_time"), "expiry": j.get("expiry_time")},
                        "payment": payment_json(row)})

    def pay_test(self):
        """Uji kunci: tanya status order_id acak. Kunci sah dijawab 404 (transaksi tidak ada), kunci salah 401."""
        cfg = pay_load()
        if not cfg["server_key"]:
            return self.send(400, {"error": "server key belum disimpan"})
        try:
            st, j = midtrans(cfg, "GET", "/v2/uji-%s/status" % uuid.uuid4().hex[:12])
        except Exception as e:
            return self.send(502, {"error": "Midtrans tidak bisa dihubungi (%s)" % type(e).__name__})
        code = str(j.get("status_code") or st)
        if code in ("401", "403"):
            return self.send(200, {"ok": False, "message": "Midtrans menolak key ini. Salin ulang server key dari dashboard Midtrans."})
        return self.send(200, {"ok": True, "message": "Midtrans menerima key ini (%s)." % cfg["env"]})

    def add_photo(self, code, req):
        row = self.get_order(code)
        if not row:
            return self.send(404, {"error": "pesanan tidak ditemukan"})
        if row["status"] != "paid":
            return self.send(402, {"error": "pesanan belum lunas"})
        area = str(req.get("area", ""))
        picked = json.loads(row["areas"])
        if area not in picked and (picked or area not in areas()):
            return self.send(400, {"error": "area bukan bagian pesanan"})
        try:
            jpeg = decode_jpeg(req.get("image", ""))
        except Exception:
            return self.send(400, {"error": "gambar harus JPEG"})
        if not picked:  # pesanan bayar dulu: area dipilih setelah lunas, satu foto per pesanan
            with db() as c:
                c.execute("UPDATE orders SET areas=? WHERE code=? AND areas='[]'", (json.dumps([area]), code))
            if area not in json.loads(self.get_order(code)["areas"]):  # unggahan lain lebih dulu memilih area
                return self.send(400, {"error": "area bukan bagian pesanan"})
        os.makedirs(os.path.join(ORDER_DIR, code), exist_ok=True)
        with open(os.path.join(ORDER_DIR, code, area + ".jpg"), "wb") as f:
            f.write(jpeg)
        with LOCK, db() as c:  # kiosk bisa mengunggah ulang foto yang sama: cetak sekali saja
            if row["with_print"] and not c.execute("SELECT 1 FROM prints WHERE code=? AND area=?", (code, area)).fetchone():
                print_queue(c, code, area)
        self.send(200, order_json(self.get_order(code)))

    def reprint(self, code):
        row = self.get_order(code)
        if not row or row["status"] != "paid":
            return self.send(404, {"error": "pesanan lunas tidak ditemukan"})
        picked = [a for a in json.loads(row["areas"]) if os.path.exists(os.path.join(ORDER_DIR, code, a + ".jpg"))]
        if not picked:
            return self.send(409, {"error": "pesanan belum punya foto"})
        with LOCK, db() as c:
            for a in picked:
                print_queue(c, code, a)
        self.send(200, print_json(code))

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

    def log_request(self, code="-", size="-"):
        # polling kiosk dan agen kamera yang berhasil tidak dicatat, supaya log 30 MB tidak habis dalam hitungan menit
        if isinstance(code, int) and code < 400 and R_QUIET.match(self.path.split("?", 1)[0]):
            return
        super().log_request(code, size)

    def log_message(self, fmt, *args):
        print("%s %s" % (self.address_string(), fmt % args), flush=True)


if __name__ == "__main__":
    print("wedb-api siap, ai=%s model=%s batas=%s bayar=%s" % (bool(KEY), MODEL, DAILY_LIMIT, PAYMENT_MODE), flush=True)
    threading.Thread(target=reconcile_loop, daemon=True).start()
    # antrean listen bawaan socketserver cuma 5: saat ramai kernel membuang koneksi dan nginx menunggu detik-an
    ThreadingHTTPServer.request_queue_size = 1024
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), H).serve_forever()
