"""Check the proposed expanded roster without issuing a release lock.

The ordinary nine-rival entry point remains independent. This module never reads
held-out payloads or starts a timer. Use synthetic observations until review.
"""

from dataclasses import dataclass
from types import MappingProxyType

from bench.native.panel import FIELD, RATTLE, engine
from bench.remaining.field import ANCILLARY, NAMES
from bench.secondary.extended import ADDITIONS
from bench.statistics.field import _hash, fingerprint
from bench.statistics.score import _score_complete

# Explicit coverage. Removing a project from the collector must not silently
# remove it from the set of opponents that a field win requires.
RIVALS = (
    "apple",
    "compcol",
    "crush",
    "ex",
    "ferrosys",
    "keramics",
    "lzfse_rust",
    "seven",
    "zazz",
    "go-apfs",
    "go-hfsplus",
    "BytesCompression",
    "ruvm",
    "graphyx",
    "prax",
    "xxfclib",
    "bitten",
    "scion",
    "cloke",
    "gaster",
    "cgo",
    "ote",
    "Rushido",
    "Debar",
    "apfs-mac",
    "Hashido",
    "CompressionWorkbench",
    "Machlator",
    "FreePascalOS",
    "Granny Smith",
    "iOSStore",
    "Orbiscrude",
)

GROUPS = MappingProxyType(
    {
        **{key: engine(key) for key in FIELD | RATTLE},
        **{key: family for key, family in ADDITIONS.items() if family != "refract"},
        **NAMES,
    }
)


def check_roster(inventory):
    """Reject missing or regrouped configurations, even when internally consistent."""
    if (
        len(GROUPS) != 68
        or len(set(RIVALS)) != len(RIVALS)
        or set(GROUPS.values()) != set(RIVALS) | {"rattle"}
        or inventory["groups"] != GROUPS
        or inventory["programs"].keys() != GROUPS.keys()
    ):
        raise ValueError("incomplete or changed roster")
    if set(inventory["support_files"]) != set(ANCILLARY):
        raise ValueError("missing or unexpected support file")
    if len({_hash(value) for value in inventory["programs"].values()}) != len(GROUPS):
        raise ValueError("duplicate program")
    for value in inventory["support_files"].values():
        _hash(value)


def check_pool(qualification, binaries, files, raw, encoded):
    if (
        len(files) != 55
        or len(set(files)) != 55
        or qualification["mode"] != "untimed"
        or qualification["raw"] != _hash(raw)
        or qualification["encoded"] != _hash(encoded)
        or qualification["programs"].keys() != binaries.keys()
    ):
        raise ValueError("wrong qualification pool")
    for name, binary in binaries.items():
        record = qualification["programs"][name]
        if (
            record["binary"] != _hash(binary)
            or record["errors"] != {}
            or sorted(record["passed"]) != sorted(files)
        ):
            raise ValueError(f"incomplete qualification for {name}")


def verify_replay(inventory, summary, replay, recheck, files, raw, encoded):
    """Check the result of the second calculation and full recheck, prior to review."""
    check_roster(inventory)
    programs = inventory["programs"]
    chosen = summary["chosen"]
    families = inventory["families"]
    if (
        len(families) != 33
        or len(set(families)) != 33
        or not set(families) <= set(files)
        or summary["observations"] != 30 * 33 * len(GROUPS)
        or replay["programs"] != len(GROUPS)
        or replay["chosen"] != chosen
        or summary["builds"].keys() != programs.keys()
        or replay["GB_s"].keys() != programs.keys()
        or chosen.keys() != set(RIVALS) | {"rattle"}
    ):
        raise ValueError("incomplete development replay")
    for family, key in chosen.items():
        if GROUPS.get(key) != family:
            raise ValueError(f"wrong selected program for {family}")
    selected = {key: programs[key] for key in chosen.values()}
    check_pool(recheck, selected, files, raw, encoded)


@dataclass(frozen=True)
class Observation:
    index: int
    file: str
    key: str
    binary: str
    support: str
    calls: int
    ns: int


def score_review_copy(plan, expected, samples):
    """Exercise the 32-rival decision rule on a fixed, externally pinned review copy.

    The caller must validate the schedule, both inputs and outputs, actual loaded
    code, and run conditions. This arithmetic check cannot establish those facts.
    """
    if fingerprint(plan) != _hash(expected):
        raise ValueError("changed review copy")
    inventory = plan["inventory"]
    check_roster(inventory)
    selected = plan["chosen"]
    if selected.keys() != set(RIVALS) | {"rattle"} or any(
        GROUPS.get(k) != name for name, k in selected.items()
    ):
        raise ValueError("wrong selected roster")
    support = fingerprint(inventory["support_files"])
    builds = {k: inventory["programs"][k] for k in selected.values()}
    files = dict(plan["files"])
    if len(set(files.values())) != 1:
        raise ValueError("unequal batch counts")

    def rows():
        for row in samples:
            if (
                row.key not in builds
                or row.binary != builds[row.key]
                or row.support != support
            ):
                raise ValueError("unselected executable or changed dependencies")
            yield row.index, row.file, GROUPS[row.key], row.calls, row.ns

    return _score_complete(files, RIVALS, rows())
