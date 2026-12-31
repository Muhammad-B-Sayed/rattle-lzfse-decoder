# Phase 4 public input pool

Each entry in [manifest.json](manifest.json) identifies one upstream family and one raw input. The family is the project that produced the content. Mirrors, package registries and Debian are distribution channels. Group any later variants with the same family. The raw manifest contains no partition assignments or timings.

The pool contains 55 families and 221,035,081 bytes. It uses 6,206 whole files. A second extraction from the cache produced identical raw files, indexes and notices. All 55 raw hashes were distinct. No whole member of 64 KiB or more appeared in two families.

| Class | Families | Single-file inputs | Total raw bytes |
| --- | ---: | ---: | ---: |
| Source | 12 | 0 | 51,595,925 |
| ELF | 11 | 11 | 45,336,448 |
| Text | 11 | 1 | 40,032,420 |
| JSON | 10 | 7 | 43,066,137 |
| Other | 11 | 8 | 41,004,151 |

## Replay

Run the commands below from this folder with Python 3.11 or newer and its standard library, including lzma. On the shared build host, check the coordinator status first and run each preparation or verification command under its rattle profile. The scripts do not start a second gate.

```sh
python3 -B prepare.py --offline --output replay
python3 -B verify.py --root replay
```

For an independent download, copy the preparation scripts, manifest and checksum file to a new directory and omit `--offline`. Without `--output`, the script writes alongside the manifest. Use a clean output directory. The script checks cached bytes too. The package mirror may retire a version, and a hosting site may change how it packages a fixed commit. If that happens, keep the lock and use the original cached file. Each cache filename is the SHA-256 of the UTF-8 URL. A checksum failure stops replay.

## What goes into an input

* `raw/` holds the benchmark bytes. Each ELF is a complete little-endian ELF64 executable or library. A source input contains original source files. Text includes a novel, manuals, guides and reference material in their published formats. Other data includes fonts, message catalogs, tabular observations and language resources.
* The reader accepts raw objects, tar archives and the data archive inside a Debian package. It reads regular files only. It never installs a package, extracts archive paths onto the filesystem, follows archive links or executes downloaded code.
* Use the order of members in the pinned archive. Remove an initial `./` from names. Apply case-sensitive Python `fnmatchcase` patterns to the whole name, so `*` can cross a slash. Ignore notices, excluded paths and empty files. Stop before the first selected member that would exceed 6 MiB. Append only whole files, with no inserted bytes, padding or text conversion. Each input must reach 2 MiB.
* `files/` records the exact member order. Every row contains the archive member name, its original byte count and SHA-256. For a standalone object the member is called `payload`. The manifest pins the index file and the concatenated bytes separately.
* JSON members are parsed individually and copied byte for byte. A multi-document input is a byte concatenation, so use the index for document boundaries. It is neither a new JSON array nor a line-delimited export.
* `verify.py` checks the saved bytes against the member and raw hashes, counts families, checks notice coverage and rejects a repeated whole member of at least 64 KiB across families. This check does not prove that unrelated projects never share code or documentation.

## Provenance and reuse

The input lock includes the exact artifact URL, version or Git commit, SHA-256, size and license record. Public terms can vary within one project. The license field summarizes the main terms for review. Check each package's notices, file headers, exceptions, bundled components and data attribution before redistributing. Keep the raw files and cached archives local unless those obligations are met. For reproduction, share the scripts and lock instead.

* Debian entries use the main archive in Debian 13.8. The retained release indexes in `release/` pin the package or source tarball digest. The index hashes matched the release file obtained over HTTPS. This preparation did not authenticate its OpenPGP signature. The [Debian documentation policy](https://www.debian.org/doc/debian-policy/ch-docs.html#copyright-information) explains package copyright files and references to common license texts. Distribution of copyleft binaries can require corresponding source.
* Source distributions use [PyPI release digest metadata](https://docs.pypi.org/api/json/), and npm tarballs retain the pinned registry integrity value in addition to SHA-256. The raw GitHub files and the edition archive use full commit identifiers. Their hashes record the bytes received over HTTPS.
* `notices/FAMILY-N.txt` is an exact copy of entry N in `notice_members`, counting from zero. A separate `FAMILY-upstream.txt` copies a pinned remote record when listed. Some records contain HTML, metadata or links to additional terms. These are evidence for license review, not a complete redistribution kit.
* The literary edition describes the underlying work as public domain in the United States and the contributors' additions as CC0. Other jurisdictions may differ. For structured data, check attribution and share-alike requirements separately from the software license. For example, [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) describes its map data as public domain, while [Schema.org](https://schema.org/docs/terms.html) publishes its vocabulary under CC BY-SA 3.0.

## Check eligibility before assigning any files

A distinct family is a project, not an independent statistical draw.
Some sources share an ecosystem. For example, GEOS, PROJ and PostGIS
work with geographic data, several projects publish Python documentation,
and three families contain fonts. Resampling the families only checks
how much the observed result depends on the mix of files.

All 55 families passed the [encoded inventory](encoded.json) check
before any assignments. Apple decoded the 56,051,458 compressed bytes
back to the original 221,035,081 bytes. Each file contains 5 to 77
`bvx2` blocks and one end marker. The pool has 1,633 `bvx2` blocks
in total and no other data block types. This pins eligibility only.

The [encoder check](encode.py) verifies the [raw inventory](manifest.sha256)
and all member hashes before encoding. It loads the pinned Apple library,
decodes each result with spare output space, checks byte equality, and
reads the actual headers. A primary source must have 2 through 6 MiB
of decoded bytes and at least one bvx2 block. Any failure stops the
entire split. Replace an ineligible family and review the revised pool
before drawing the seed. Keep the actual packets outside the checkout.

Run the following from the repository root to reproduce the pool. Set
`RAW` to the verified extraction directory and `PACKETS` to a new path
outside the checkout. Reuse the same packets for all decoders.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- \
    python3 -B -m bench.sources.encode "$RAW" "$PACKETS"
cmp "$PACKETS/encoded.json" bench/sources/encoded.json
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- \
    python3 -B -m bench.sources.partition "$PACKETS"
```

The last command validates the complete pool without a seed. It checks
both committed inventories, the encoder identity and every packet's size,
hash and block counts. After protocol approval and publication of both
locks and the seed, append `--assign SEED_FILE OUTPUT` to replay the split.
The seed file contains exactly 64 lowercase hex digits with an optional
final line feed. The output records both hashes and the one seed.
An existing split file cannot be overwritten.
