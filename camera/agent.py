"""Agen kamera RTSP untuk photobooth WE Dusun Bambu.

Browser tidak bisa membuka RTSP. Agen ini membuka stream kamera dengan ffmpeg, mengambil satu
frame tiap beberapa detik, lalu mengirimnya ke backend (POST /api/captures). Alamat kamera dan
jedanya diatur dari halaman /pengaturan.html; agen membaca ulang pengaturan tiap 5 detik.

Agen harus berjalan di mesin yang bisa menjangkau kamera:
  - di server (layanan "cam" pada docker-compose.yml), atau
  - di komputer kiosk yang satu jaringan dengan kamera:
      API_BASE=https://photobooth.reddie.id CAMERA_TOKEN=... python3 agent.py
    (butuh python3 dan ffmpeg). Jalankan satu agen saja.

Hanya pustaka standar Python.
"""
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

API = os.environ.get("API_BASE", "http://api:8000").rstrip("/")
TOKEN = os.environ.get("CAMERA_TOKEN", "").strip()
WORK = tempfile.mkdtemp(prefix="wedb-cam-")
FRAME = os.path.join(WORK, "frame.jpg")
ERRLOG = os.path.join(WORK, "ffmpeg.log")
ALIVE = os.environ.get("ALIVE_FILE", "/tmp/agent.alive")


def call(path, data=None, ctype="application/json"):
    req = urllib.request.Request(API + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"X-Camera-Token": TOKEN, "Content-Type": ctype, "User-Agent": "wedb-cam/1"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def report(state, message=""):
    try:
        call("/api/camera/status", json.dumps({"state": state, "message": message}).encode())
    except Exception as e:
        print("lapor gagal:", e, flush=True)


def scrub(text):
    """Buang nama pengguna dan kata sandi kamera dari pesan sebelum dicatat atau dilaporkan."""
    return re.sub(r"(rtsps?://)[^@/\s]*@", r"\1***@", text)


def ffmpeg_cmd(cfg):
    url = cfg["rtsp_url"]
    vf = "fps=1/%d,scale='min(1600,iw)':-2" % cfg["interval"]
    if cfg.get("mirror"):
        vf += ",hflip"
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    if url.startswith("rtsp"):
        cmd += ["-rtsp_transport", cfg.get("transport", "tcp")]
    # hanya frame kunci yang didekode: cukup untuk satu foto tiap beberapa detik, hemat CPU
    cmd += ["-skip_frame", "nokey", "-i", url, "-an", "-vf", vf, "-fps_mode", "vfr", "-q:v", "3",
            "-f", "image2", "-update", "1", "-atomic_writing", "1", "-y", FRAME]
    return cmd


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()


def main():
    if not TOKEN:
        raise SystemExit("CAMERA_TOKEN belum diisi")
    print("agen kamera siap, backend", API, flush=True)
    proc, key, seen, started, last_frame, wait_until, backoff = None, None, 0.0, 0.0, 0.0, 0.0, 5
    while True:
        open(ALIVE, "w").close()
        try:
            cfg = call("/api/camera/agent")
        except Exception as e:
            print("backend belum terjangkau:", e, flush=True)
            time.sleep(5)
            continue
        active = cfg.get("source") == "rtsp" and bool(cfg.get("rtsp_url"))
        new_key = json.dumps([cfg.get(k) for k in ("rtsp_url", "transport", "interval", "mirror")]) if active else None
        if new_key != key:  # pengaturan berubah: mulai ulang ffmpeg
            stop(proc)
            proc, key, wait_until, backoff = None, new_key, 0.0, 5
            if not active:
                report("idle")
        if active and proc is None and time.time() >= wait_until:
            report("connecting")
            proc = subprocess.Popen(ffmpeg_cmd(cfg), stdout=subprocess.DEVNULL, stderr=open(ERRLOG, "w"))
            started = last_frame = time.time()
            print("menyambung ke", scrub(cfg["rtsp_url"]), flush=True)
        # tunggu 5 detik sambil mengirim frame baru
        end = time.time() + 5
        while time.time() < end:
            if proc is not None:
                try:
                    m = os.path.getmtime(FRAME)
                except OSError:
                    m = 0
                if m > seen and m >= started:
                    seen = m
                    try:
                        call("/api/captures", open(FRAME, "rb").read(), "image/jpeg")
                        last_frame, backoff = time.time(), 5
                    except urllib.error.HTTPError as e:
                        print("kirim frame ditolak:", e.code, flush=True)
                    except Exception as e:
                        print("kirim frame gagal:", e, flush=True)
                if proc.poll() is not None:
                    err = scrub(open(ERRLOG).read().strip()[-240:]) or "ffmpeg berhenti (kode %s)" % proc.returncode
                    print("stream putus:", err, flush=True)
                    report("error", err)
                    proc, wait_until, backoff = None, time.time() + backoff, min(backoff * 2, 60)
                    break
                if time.time() - last_frame > max(30, cfg["interval"] * 4):
                    print("tidak ada frame baru, sambung ulang", flush=True)
                    report("error", "kamera tersambung tetapi tidak mengirim gambar")
                    stop(proc)
                    proc, wait_until, backoff = None, time.time() + backoff, min(backoff * 2, 60)
                    break
            time.sleep(0.5)


if __name__ == "__main__":
    main()
