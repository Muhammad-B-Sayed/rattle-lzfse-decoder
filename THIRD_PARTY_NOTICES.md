# Third-party notices

The [BSD 3-Clause license](LICENSE) covers the original work in rattle-lzfse.
Third-party material retains its own copyright and license.

## Apple LZFSE

Copyright (c) 2015-2016, Apple Inc. All rights reserved.

The format definitions, decoding tables and compatibility tests draw on
[Apple's LZFSE implementation](https://github.com/lzfse/lzfse/tree/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd).
The [Apple copyright notice, conditions and disclaimer](LICENSES/Apple-LZFSE.txt)
are included with this source distribution. Keep them with any redistribution
of material covered by those terms.

The verification tools load a separately built copy of Apple's C library.
The Rattle decoder does not link it.

## Rattle and AnTT

[Anthropic's Rattle toolchain](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)
is a separate build dependency. Its [Apache 2.0 license](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/LICENSE)
and [notices](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/NOTICE)
include references to [standard library components](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/NOTICE).
This source package contains no prebuilt decoder or compiler. Review the
notices for linked components before distributing binaries.

## Comparison programs and test inputs

The benchmark tools identify external projects by revision and file digest.
The [original survey](bench/alternatives/decoders.json), [additional sources](bench/secondary/leads.json)
and [follow-up inputs](bench/remaining/inputs.json) identify the projects used
by the adapters. Downloads and locally generated ports stay outside this
source distribution.

The [corpus manifest](bench/sources/manifest.json) records the input sources
and their licenses. The published tables contain measurements and identifiers.
They do not contain the source archives, fonts, programs or other input files.
See [corpus provenance](bench/sources/README.md#provenance-and-reuse) before
redistributing any of those files.
