"""Read regular files from a pinned tar, Debian archive, or raw object."""
import io
from pathlib import PurePosixPath
import tarfile

MIB = 1024**2

def deb_payload(f):
    if f.read(8) != b"!<arch>\n":
        raise ValueError("not an ar archive")
    while h := f.read(60):
        if len(h) != 60 or h[58:] != b"`\n":
            raise ValueError("bad ar header")
        n = int(h[48:58])
        if not 0 <= n <= 32*MIB:
            raise ValueError("invalid ar member size")
        if h[:16].strip().rstrip(b"/") in (b"data.tar.xz", b"data.tar.gz"):
            return io.BytesIO(f.read(n))
        f.seek(n + n % 2, 1)
    raise ValueError("no supported data.tar in deb")

def members(path, kind):
    # Never extract paths, follow archive links, import, or run any payload.
    with path.open("rb") as f:
        if kind == "raw":
            yield "payload", path.stat().st_size, f
            return
        if kind not in ("deb", "tar"):
            raise ValueError(kind)
        source = deb_payload(f) if kind == "deb" else f
        seen = set()
        size = 0
        with tarfile.open(fileobj=source, mode="r|*") as t:
            for obj in t:
                if not obj.isfile() or obj.issparse():
                    continue
                name = obj.name.removeprefix("./")
                if not name or name.startswith("/") or ".." in PurePosixPath(name).parts or name in seen:
                    raise ValueError("unsafe or duplicate member " + repr(name))
                seen.add(name)
                size += obj.size
                if obj.size < 0 or size > 256*MIB or len(seen) > 50000:
                    raise ValueError("archive exceeds preparation budget")
                with t.extractfile(obj) as payload:
                    yield name, obj.size, payload
