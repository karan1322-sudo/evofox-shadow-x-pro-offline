#!/usr/bin/env python3
"""EvoFox Shadow X Pro — Instant 100% Offline WebHID Configurator Server."""

import argparse
import gzip
import http.client
import mimetypes
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SITE_DIR = BASE_DIR / "site"
HEALTH_TOKEN = b"evofox-shadowxpro-offline"

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
}

COMPRESSIBLE_EXTS = {".html", ".js", ".css", ".json", ".svg", ".txt", ".ico"}


def load_site_into_ram(site_root: Path):
    """Preload and pre-gzip all static assets into RAM for sub-millisecond serving."""
    cache = {}
    raw_total = 0
    gz_total = 0

    for file_path in site_root.rglob("*"):
        if not file_path.is_file():
            continue
        rel = "/" + file_path.relative_to(site_root).as_posix()
        raw = file_path.read_bytes()
        ext = file_path.suffix.lower()
        mime = MIME_OVERRIDES.get(
            ext, mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        )

        gz = None
        if ext in COMPRESSIBLE_EXTS and len(raw) >= 256:
            compressed = gzip.compress(raw, compresslevel=6)
            if len(compressed) < len(raw):
                gz = compressed

        if rel.startswith("/shadowxpro/_next/static/"):
            cc = "public, max-age=31536000, immutable"
        elif ext in {".png", ".svg", ".ico", ".woff2"}:
            cc = "public, max-age=86400"
        else:
            cc = "no-cache"

        cache[rel] = (raw, gz, mime, cc)
        raw_total += len(raw)
        gz_total += len(gz) if gz is not None else len(raw)

    return cache, raw_total, gz_total


CACHE, RAW_BYTES, GZ_BYTES = load_site_into_ram(SITE_DIR)


class FastOfflineHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    rbufsize = 65536
    wbufsize = 65536

    def log_message(self, format, *args):
        # Skip default logging which calls blocking socket.getfqdn() while offline
        return

    def _resolve(self, raw_path: str):
        path = urllib.parse.urlsplit(raw_path).path or "/"
        if path == "/__health":
            return (HEALTH_TOKEN, None, "text/plain; charset=utf-8", "no-store")
        if path in ("/", "/index.html"):
            return CACHE.get("/index.html")
        if path in ("/detail", "/detail/", "/detail.html", "/detail.txt"):
            return CACHE.get("/detail.html")
        entry = CACHE.get(path)
        if entry is not None:
            return entry
        if not path.startswith("/shadowxpro/"):
            alt = CACHE.get("/shadowxpro" + path)
            if alt is not None:
                return alt
        if "." not in Path(path).name:
            return CACHE.get("/index.html")
        return None

    def _send_entry(self, head_only: bool = False):
        entry = self._resolve(self.path)
        if entry is None:
            msg = f"Not Found: {self.path}".encode("utf-8")
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            if not head_only:
                self.wfile.write(msg)
            print(f"[404] {self.path}", flush=True)
            return

        raw, gz, mime, cache_control = entry
        accept_enc = self.headers.get("Accept-Encoding", "")
        use_gzip = gz is not None and "gzip" in accept_enc
        payload = gz if use_gzip else raw

        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("Access-Control-Allow-Origin", "*")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        if not head_only:
            self.wfile.write(payload)

    def do_GET(self):
        self._send_entry(head_only=False)

    def do_HEAD(self):
        self._send_entry(head_only=True)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "keep-alive")
        self.end_headers()


class IPv4Server(ThreadingHTTPServer):
    address_family = socket.AF_INET
    allow_reuse_address = True
    daemon_threads = True


class IPv6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    allow_reuse_address = True
    daemon_threads = True

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        except OSError:
            pass
        super().server_bind()


def is_our_server_running(port: int) -> bool:
    conn = None
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.35)
        conn.request("GET", "/__health")
        resp = conn.getresponse()
        return resp.status == 200 and resp.read().strip() == HEALTH_TOKEN
    except Exception:
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def find_chromium_browser():
    """Find Chrome, Edge, or Brave executable for WebHID / --app mode."""
    if sys.platform.startswith("win"):
        roots = [
            os.environ.get("PROGRAMFILES", ""),
            os.environ.get("PROGRAMFILES(X86)", ""),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        rel_candidates = [
            r"Google\Chrome\Application\chrome.exe",
            r"Microsoft\Edge\Application\msedge.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
        ]
        for r in roots:
            if not r:
                continue
            for rel in rel_candidates:
                p = Path(r) / rel
                if p.is_file():
                    return str(p)
        for name in ("chrome", "msedge", "brave"):
            found = shutil.which(name)
            if found:
                return found
    else:
        for name in (
            "google-chrome",
            "google-chrome-stable",
            "chromium",
            "chromium-browser",
            "microsoft-edge",
            "brave-browser",
        ):
            found = shutil.which(name)
            if found:
                return found
    return None


def launch_browser(url: str, app_mode: bool = False):
    browser = find_chromium_browser()
    if app_mode and browser:
        try:
            kwargs = {}
            if sys.platform.startswith("win"):
                kwargs["creationflags"] = 0x00000008
            subprocess.Popen(
                [browser, f"--app={url}", "--window-size=1280,820"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **kwargs,
            )
            return
        except Exception:
            pass
    if browser:
        try:
            kwargs = {}
            if sys.platform.startswith("win"):
                kwargs["creationflags"] = 0x00000008
            subprocess.Popen(
                [browser, url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **kwargs,
            )
            return
        except Exception:
            pass
    webbrowser.open(url)


def bind_servers(preferred_port: int):
    for port in [preferred_port] + list(range(preferred_port + 1, preferred_port + 20)):
        v4 = None
        v6 = None
        try:
            v4 = IPv4Server(("127.0.0.1", port), FastOfflineHandler)
        except OSError:
            continue
        try:
            v6 = IPv6Server(("::1", port), FastOfflineHandler)
        except OSError:
            v6 = None
        return port, v4, v6
    raise SystemExit("Could not bind any local port between 8080 and 8099.")


def main():
    parser = argparse.ArgumentParser(description="EvoFox Shadow X Pro Offline Configurator")
    parser.add_argument("--port", type=int, default=8080, help="Port to listen on (default: 8080)")
    parser.add_argument("--open", action="store_true", help="Open automatically in browser tab")
    parser.add_argument("--app", action="store_true", help="Open automatically as standalone app window")
    args = parser.parse_args()

    if not SITE_DIR.is_dir() or "/index.html" not in CACHE:
        raise SystemExit(f"ERROR: Missing site files in {SITE_DIR}")

    if is_our_server_running(args.port):
        url = f"http://localhost:{args.port}"
        print(f"EvoFox Shadow X Pro Offline is already running at {url}")
        if args.open or args.app:
            launch_browser(url, app_mode=args.app)
        return

    port, v4, v6 = bind_servers(args.port)
    url = f"http://localhost:{port}"

    threads = [threading.Thread(target=v4.serve_forever, daemon=True)]
    if v6 is not None:
        threads.append(threading.Thread(target=v6.serve_forever, daemon=True))
    for t in threads:
        t.start()

    bind_info = "127.0.0.1 + ::1 (dual-stack)" if v6 else "127.0.0.1"
    print("=" * 60)
    print("  EvoFox Shadow X Pro — 100% Offline WebHID Configurator")
    print("=" * 60)
    print(f"  URL       : {url}")
    print(f"  Binding   : {bind_info}")
    print(f"  RAM Cache : {len(CACHE)} files ({RAW_BYTES / 1024:.0f} KB raw / {GZ_BYTES / 1024:.0f} KB gzip)")
    print("  WebHID    : Supported in Chrome, Edge, or Brave")
    print("  Quit      : Press Ctrl+C in this window")
    print("=" * 60, flush=True)

    if args.open or args.app:
        launch_browser(url, app_mode=args.app)

    stop_event = threading.Event()

    def handle_stop(signum, frame):
        stop_event.set()

    signal.signal(signal.SIGINT, handle_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_stop)

    try:
        while not stop_event.is_set():
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        v4.shutdown()
        v4.server_close()
        if v6 is not None:
            v6.shutdown()
            v6.server_close()
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
