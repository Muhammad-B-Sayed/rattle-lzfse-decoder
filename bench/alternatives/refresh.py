"""Snapshot the public GitHub and crates.io searches for a fresh source review."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def results(url):
    host = urlsplit(url).netloc
    if not url.startswith("https://") or host not in ("api.github.com", "crates.io"):
        raise ValueError("unexpected registry")
    req = Request(url, headers={"User-Agent": "rattle-lzfse-comparison (public source survey)"})
    with urlopen(req, timeout=30) as response:
        data = response.read(4_000_001)
        if len(data) > 4_000_000:
            raise ValueError("response too large")
    report = json.loads(data)
    if host == "api.github.com":
        if report["incomplete_results"]:
            raise ValueError("incomplete GitHub search")
        rows = report["items"]
        total = report["total_count"]
        fields = ("full_name", "default_branch", "pushed_at", "fork", "description")
    else:
        rows = report["crates"]
        total = report["meta"]["total"]
        fields = ("id", "max_stable_version", "repository", "description")
    if total != len(rows):
        raise ValueError(f"search needs pagination: got {len(rows)} of {total}")
    return [{k: row[k] for k in fields} for row in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="new file outside the checkout")
    args = parser.parse_args()
    if args.snapshot.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error("write the snapshot outside the checkout")
    lock = json.loads(Path(__file__).with_name("decoders.json").read_text())
    record = {"utc": datetime.now(timezone.utc).isoformat(), "searches": []}
    for query in lock["search"]:
        if record["searches"]:
            time.sleep(3)
        found = results(query["url"])
        record["searches"].append(dict(url=query["url"], results=found))
        print(len(found), query["url"], flush=True)
    with args.snapshot.open("x") as out:
        print(json.dumps(record, indent=2, sort_keys=True), file=out)


if __name__ == "__main__":
    main()
