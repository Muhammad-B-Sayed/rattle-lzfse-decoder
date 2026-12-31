"""Serial, bounded HTTPS retrieval. No package manager or install step."""
import base64
import hashlib
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = Path(__file__).resolve().parent
CACHE = BASE / "cache"
MAX_DOWNLOAD = 32 * 1024**2

def digest(path, alg="sha256"):
    h = hashlib.new(alg)
    with path.open("rb") as f:
        for buf in iter(lambda: f.read(131072), b""):
            h.update(buf)
    return h.hexdigest()

def checked(path, item):
    if item.get("size") and path.stat().st_size != item["size"]:
        raise ValueError("size mismatch for " + item["url"])
    if item.get("sha256") and digest(path) != item["sha256"]:
        raise ValueError("SHA-256 mismatch for " + item["url"])
    if item.get("integrity"):
        actual = base64.b64encode(bytes.fromhex(digest(path, "sha512"))).decode()
        if item["integrity"] != "sha512-" + actual:
            raise ValueError("registry integrity mismatch for " + item["url"])
    return path

class HTTPSOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise ValueError("non-HTTPS redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def fetch(item, offline=False):
    url = item["url"]
    if not url.startswith("https://"):
        raise ValueError(url)
    CACHE.mkdir(exist_ok=True)
    path = CACHE / hashlib.sha256(url.encode()).hexdigest()
    if path.exists():
        return checked(path, item)
    if offline:
        raise FileNotFoundError(url)
    tmp = path.with_suffix(".part")
    req = urllib.request.Request(url, headers={"User-Agent": "Public-corpus-research/1.0"})
    try:
        for pause in (1, 4, 16):
            time.sleep(pause)
            try:
                with urllib.request.build_opener(HTTPSOnly()).open(req, timeout=45) as resp, tmp.open("wb") as f:
                    for buf in iter(lambda: resp.read(131072), b""):
                        if f.tell() + len(buf) > MAX_DOWNLOAD:
                            raise ValueError("download cap exceeded")
                        f.write(buf)
                checked(tmp, item)
                os.replace(tmp, path)
                return path
            except urllib.error.HTTPError as e:
                if e.code not in (500, 502, 503, 504) or pause == 16:
                    raise
                if e.headers.get("Retry-After"):
                    raise
            except (urllib.error.URLError, TimeoutError):
                if pause == 16:
                    raise
    finally:
        tmp.unlink(missing_ok=True)
