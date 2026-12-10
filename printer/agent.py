"""Agen printer foto untuk photobooth WE Dusun Bambu (DNP DS-RX1HS, kertas 4R / 6x4 inci).

Printer tersambung kabel USB ke satu komputer. Agen ini jalan di komputer itu: mengambil tugas dari
antrean cetak backend (GET /api/print/next), mengunduh foto final pesanan, mengirimnya ke driver printer,
lalu melaporkan hasilnya. Sistem operasi dikenali sendiri:
  - macOS dan Linux: CUPS (lp, lpstat) dengan driver Gutenprint 5.3 (backend gutenprint53+usb) atau driver DNP.
    Backend Gutenprint membaca printer lewat USB; agen meneruskan sisa kertas yang ia laporkan ke dashboard.
  - Windows: PowerShell + System.Drawing ke driver DNP Windows.
Nama printer juga dicari sendiri (nama yang memuat DNP, RX1, atau DS-RX). PRINTER_NAME menimpanya.

  API_BASE=https://localhost CAMERA_TOKEN=... python3 agent.py

Variabel lain: PRINTER_NAME, PRINT_OPTIONS (opsi lp tambahan, contoh "-o StpLaminate=Matte"),
SSL_CERT_FILE (CA server LAN), ALIVE_FILE. Hanya pustaka standar Python.
"""
import json
import os
import platform
import re
import shlex
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

API = os.environ.get("API_BASE", "https://localhost").rstrip("/")
TOKEN = os.environ.get("CAMERA_TOKEN", "").strip()
WANT = os.environ.get("PRINTER_NAME", "").strip()
OPTIONS = shlex.split(os.environ.get("PRINT_OPTIONS", ""))
ALIVE = os.environ.get("ALIVE_FILE", os.path.join(tempfile.gettempdir(), "wedb-print.alive"))
OS = platform.system()  # Darwin, Linux, Windows
WINDOWS = OS == "Windows"
WORK = tempfile.mkdtemp(prefix="wedb-print-")
JOB_TIMEOUT = 240  # DS-RX1HS mencetak 4R dalam ~10 detik; sisanya cadangan untuk antrean dan pemanasan
DNP = re.compile(r"dnp|rx1|ds-?rx", re.I)


def call(path, data=None):
    req = urllib.request.Request(API + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"X-Camera-Token": TOKEN, "Content-Type": "application/json", "User-Agent": "wedb-print/1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def post(path, obj):
    return json.loads(call(path, json.dumps(obj).encode()))


def run(cmd, timeout=60):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


def ps(script, env=None):
    """Jalankan PowerShell. Nilai masuk lewat variabel lingkungan supaya nama printer dan berkas tidak perlu di-escape."""
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                          text=True, timeout=JOB_TIMEOUT, env=dict(os.environ, **(env or {})))


# ---------- CUPS (macOS, Linux) ----------
def cups_printers():
    _, out = run(["lpstat", "-e"])
    return [x for x in out.splitlines() if x and " " not in x]


def cups_state(name):
    """(siap, pesan). CUPS menghentikan antrean bila printer galat (pita habis, kertas macet)."""
    code, out = run(["lpstat", "-l", "-p", name])
    if code:
        return False, "printer %s tidak ditemukan di CUPS" % name
    if "disabled" in out.split("\n", 1)[0]:
        reason = " ".join(out.split("\n", 1)[1:]).strip().replace("\t", " ")
        return False, "antrean berhenti: " + (re.sub(r"\s+", " ", reason)[:200] or "periksa printer")
    return True, cups_supply(name)


def cups_supply(name):
    """Sisa kertas yang dibaca backend Gutenprint dari printer, contoh "701 native prints remaining on 6x4 (PC) media"."""
    try:
        _, out = run(["ipptool", "-tv", "ipp://localhost/printers/" + urllib.parse.quote(name),
                      "get-printer-attributes.test"], timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return ""  # ipptool tidak ada (paket cups-ipp-utils di Linux)
    m = re.search(r"marker-message \(\w+\) = (.+)", out)
    if not m:
        return ""
    n = re.match(r"(\d+) native prints remaining on (.+?) media", m.group(1).strip())
    return "sisa %s lembar %s" % n.groups() if n else m.group(1).strip()[:120]


def cups_media(name):
    """Antrean Gutenprint untuk DS-RX1 memakai B7 (3.5x5) sebagai ukuran bawaan, jadi 4R harus diminta."""
    _, out = run(["lpstat", "-v", name])
    return ["-o", "PageSize=w288h432"] if "gutenprint" in out else []


def cups_resume(name):
    """Setelah kru mengganti pita atau kertas, CUPS tidak menjalankan antrean lagi sendiri."""
    run(["cupsenable", name])


def cups_print(name, path, title):
    # fill = penuh tanpa tepi putih; driver DNP: ukuran 4x6 diatur di opsi bawaan antrean atau PRINT_OPTIONS
    code, out = run(["lp", "-d", name, "-t", title, "-o", "print-scaling=fill"] + cups_media(name) + OPTIONS + [path])
    m = re.search(r"request id is (\S+)", out)
    if code or not m:
        return out or "lp gagal (kode %s)" % code
    job, end = m.group(1), time.time() + JOB_TIMEOUT
    while time.time() < end:
        time.sleep(2)
        _, pending = run(["lpstat", "-o", name])
        if not re.search(r"^%s\s" % re.escape(job), pending, re.M):
            return ""
        ok, msg = cups_state(name)
        if not ok:
            run(["cancel", job])  # jangan sampai tercetak sendiri saat antrean jalan lagi, lalu dicetak ulang kru
            return msg
    run(["cancel", job])
    return "printer tidak selesai dalam %d detik" % JOB_TIMEOUT


# ---------- Windows ----------
WIN_PRINT = r"""
Add-Type -AssemblyName System.Drawing
$img = [System.Drawing.Image]::FromFile($env:WEDB_FILE)
$doc = New-Object System.Drawing.Printing.PrintDocument
$doc.PrinterSettings.PrinterName = $env:WEDB_PRINTER
if (-not $doc.PrinterSettings.IsValid) { throw "printer tidak ditemukan" }
$doc.DocumentName = $env:WEDB_TITLE
$doc.DefaultPageSettings.Landscape = $img.Width -gt $img.Height
$doc.DefaultPageSettings.Margins = New-Object System.Drawing.Printing.Margins(0, 0, 0, 0)
$doc.add_PrintPage({ param($s, $e)
  # isi penuh halaman 4R tanpa tepi putih: skala sisi terpendek, potong sisanya di tengah
  $b = $e.PageBounds; $e.Graphics.TranslateTransform(-$e.PageSettings.HardMarginX, -$e.PageSettings.HardMarginY)
  $k = [Math]::Max($b.Width / $img.Width, $b.Height / $img.Height)
  $w = $img.Width * $k; $h = $img.Height * $k
  $e.Graphics.InterpolationMode = 'HighQualityBicubic'
  $e.Graphics.DrawImage($img, ($b.Width - $w) / 2, ($b.Height - $h) / 2, $w, $h)
})
$doc.Print(); $img.Dispose()
"""
WIN_PENDING = r"@(Get-PrintJob -PrinterName $env:WEDB_PRINTER | Where-Object DocumentName -eq $env:WEDB_TITLE | ForEach-Object { [string]$_.JobStatus }) -join ','"


def win_printers():
    return [x.strip() for x in ps("Get-Printer | ForEach-Object Name").stdout.splitlines() if x.strip()]


def win_state(name):
    p = ps("$p = Get-Printer -Name $env:WEDB_PRINTER -ErrorAction Stop; \"$($p.PrinterStatus)|$($p.WorkOffline)\"",
           {"WEDB_PRINTER": name})
    status, _, offline = p.stdout.strip().partition("|")
    if p.returncode:
        return False, "printer %s tidak ditemukan di Windows" % name
    if offline == "True":
        return False, "printer offline, periksa kabel USB dan daya"
    if status not in ("Normal", "Printing", "Processing", "0"):
        return False, "status printer: " + status
    return True, ""


def win_print(name, path, title):
    env = {"WEDB_FILE": path, "WEDB_PRINTER": name, "WEDB_TITLE": title}
    p = ps(WIN_PRINT, env)
    if p.returncode:
        return (p.stderr or p.stdout).strip()[-200:] or "PowerShell gagal mencetak"
    end = time.time() + JOB_TIMEOUT
    while time.time() < end:
        time.sleep(2)
        status = ps(WIN_PENDING, env).stdout.strip()
        if not status:
            return ""
        if re.search(r"Error|Offline|PaperOut|Blocked|UserIntervention", status):
            return "printer melaporkan " + status
    return "printer tidak selesai dalam %d detik" % JOB_TIMEOUT


printers, state, send, resume = (win_printers, win_state, win_print, lambda name: None) if WINDOWS else \
    (cups_printers, cups_state, cups_print, cups_resume)


def find_printer():
    names = printers()
    if WANT:
        return WANT if WANT in names else None
    return next((n for n in names if DNP.search(n)), None)


def main():
    if not TOKEN:
        raise SystemExit("CAMERA_TOKEN belum diisi")
    print("agen printer siap, OS %s, backend %s" % (OS, API), flush=True)
    name, last, resumed = None, None, 0.0
    while True:
        open(ALIVE, "w").close()
        name = find_printer() if name is None else name
        ok, msg = state(name) if name else (False, "printer %s belum terpasang di %s" % (WANT or "DNP", OS))
        if name and not ok and time.time() - resumed > 60:
            resume(name)
            resumed = time.time()
        report = ("ok" if ok else "error", msg)
        try:
            if report != last:
                print("printer %s: %s %s" % (name or "-", *report), flush=True)
            post("/api/print/status", {"state": report[0], "message": msg, "printer": name or "", "os": OS})
            last = report
            job = json.loads(call("/api/print/next"))["job"] if ok else None
        except Exception as e:
            print("backend belum terjangkau:", e, flush=True)
            time.sleep(5)
            continue
        if not ok:
            name = None  # cari ulang: kabel dicabut, antrean dihapus, nama berubah
        if not job:
            time.sleep(3)
            continue
        title = "wedb-%s-%s" % (job["code"], job["area"])
        path = os.path.join(WORK, title + ".jpg")
        try:
            with open(path, "wb") as f:
                f.write(call(job["url"]))
            err = send(name, path, title)
        except Exception as e:
            err = "gagal menyiapkan foto: %s" % e
        print("cetak %s: %s" % (title, err or "selesai"), flush=True)
        try:
            post("/api/print/%d" % job["id"], {"ok": not err, "message": err})
        except Exception as e:
            print("lapor hasil gagal:", e, flush=True)
        try:
            os.remove(path)
        except OSError:
            pass


if __name__ == "__main__":
    main()
