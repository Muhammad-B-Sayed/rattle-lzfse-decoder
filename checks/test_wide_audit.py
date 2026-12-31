"""Standalone proof actions must be checked even without a linked program."""

import unittest

from checks.wide_audit import COMPARISONS, FILE_PROOFS, STANDALONE, check_actions


class StandaloneChecks(unittest.TestCase):
    def setUp(self):
        self.assertEqual(STANDALONE, {"capacity", "fastclaims"})
        self.assertEqual(FILE_PROOFS, {"capacity", "fastclaims", "format/claims"})
        self.targets = [{"id": p, "label": f"//{p}:{p.split('/')[-1]}"} for p in sorted(FILE_PROOFS)]
        self.actions = [
            dict(targetId=p, mnemonic=kind,
                 arguments=["--untracked"] if kind == "RattleTheorem" else [])
            for p in sorted(FILE_PROOFS) for kind in ("RattleTheorem", "RattleTyping")
        ]

    def check(self, actions):
        return check_actions(dict(targets=self.targets, actions=actions), set(), FILE_PROOFS)

    def test_standalone_only(self):
        self.assertEqual(self.check(self.actions), {})

    def test_each_action_required(self):
        for i, a in enumerate(self.actions):
            with self.subTest(action=a):
                with self.assertRaisesRegex(ValueError, f"//{a['targetId']}: missing {a['mnemonic']}"):
                    self.check(self.actions[:i] + self.actions[i+1:])

    def test_forbidden_option(self):
        for a in self.actions:
            with self.subTest(action=a):
                modified = dict(a, arguments=a["arguments"] + ["--unproved"])
                with self.assertRaisesRegex(ValueError, "unexpected proof option"):
                    self.check([modified if x is a else x for x in self.actions])


class ComparisonChecks(unittest.TestCase):
    def test_unexpected_options(self):
        from checks.wide_audit import PROGRAMS, verdict_options
        for label in PROGRAMS | COMPARISONS.keys() | {f"//probe/timing:{v}" for v in ("avx2", "avx512", "scalar")}:
            for option in ("--profile", "--stack-size", "--profile=test", "-O1", "--unknown"):
                with self.subTest(label=label, option=option), self.assertRaisesRegex(ValueError, "verdict options"):
                    verdict_options(label, ["--no-fallback", "-O3", option, "arg"])

    def test_file_program_verdicts(self):
        self.assertEqual(set(COMPARISONS), {"//cli:reference", "//cli:rattle_lzfse"})
        self.assertEqual(COMPARISONS["//cli:rattle_lzfse"] - COMPARISONS["//cli:reference"],
                         {"decoder", "lzvn", "fse"})
        for label, packages in COMPARISONS.items():
            targets = [dict(id=label, label=label)]
            actions = [dict(targetId=label, mnemonic="RattleTheorem", arguments=["--untracked"])]
            flags = ["verdict", "--no-fallback", "-O3", "--whole-program",
                     "out/bin/" + label[2:].replace(":", "/") + ".theorem"]
            for package in sorted(packages):
                crate = package.split("/")[-1]
                targets.append(dict(id=package, label=f"//{package}:{crate}"))
                actions += [dict(targetId=package, mnemonic="RattleTheorem", arguments=["--untracked"]),
                            dict(targetId=package, mnemonic="RattleTyping", arguments=[])]
                flags.append(f"out/bin/{package}/{crate}.typing")

            def check(args):
                verdict = dict(targetId=label, mnemonic="RattleVerdict", arguments=args)
                return check_actions(dict(targets=targets, actions=actions + [verdict]), {label}, ())

            self.assertEqual(check(flags)[label]["processor"], "default")
            # The pinned Rattle rule omits --no-fallback for fallback = True.
            with self.assertRaisesRegex(ValueError, label):
                check([arg for arg in flags if arg != "--no-fallback"])
            for bad in [flags[:-1], flags + [flags[-1]], flags + ["--axiom", "X"],
                        flags + ["--processor", "x86-64-v3"], flags + ["--processor=x86-64-v3"],
                        *(flags[:i] + flags[i+1:] for i in range(5))]:
                with self.subTest(program=label, options=bad), self.assertRaises(ValueError):
                    check(bad)


class CompactChecks(unittest.TestCase):
    def setUp(self):
        self.root = "sliced::decode_into"
        read = "shlx r11,QWORD PTR [rbp+r10*1-0x8],r8"
        rows = [f"mov ecx,DWORD PTR [rdi+r{i}*4]" for i in range(8, 12)]
        keys = [f"r{i}+r8*8" for i in (9, 10, 12)]
        totals = [f"movzx esi,BYTE PTR [{key}+0x6]" for key in keys]
        masks = [f"movzx esi,WORD PTR [{key}+0x4]" for key in keys]
        payload = [op for key in keys for op in
                   (f"mov esi,DWORD PTR [{key}]", f"movzx esi,BYTE PTR [{key}+0x7]")]
        self.ops = rows + [read] + totals + masks + [read] + payload

    def inspect(self, ops, **extra):
        from checks.wide_audit import compact_tables
        return compact_tables({self.root: list(enumerate(ops)), **extra}, self.root)

    def test_reached_sites(self):
        result = self.inspect(self.ops)
        self.assertEqual(result["literal_sites"], [0, 1, 2, 3])
        self.assertEqual(result["command_sites"], list(range(5, 11)) + list(range(12, 18)))

    def test_packed_tail(self):
        rows = []
        for i in range(4):
            offset = 0x80 + i * 8
            rows.extend([f"mov r11,QWORD PTR [rsp+{offset:#x}]",
                         "mov ecx,DWORD PTR [rdi+r11*4]",
                         "movzx edx,BYTE PTR [rdi+r11*4+0x1]",
                         "mov r11,rcx", "shr r11,0x10",
                         f"mov QWORD PTR [rsp+{offset:#x}],r11"])
        self.assertEqual(self.inspect(rows + self.ops[4:])["literal_sites"], [1, 7, 13, 19])
        for index, bad in [(2, "movzx edx,BYTE PTR [rdi+r11*4+0x2]"),
                           (8, "movzx edx,BYTE PTR [rdi+r10*4+0x1]"),
                           (8, "movzx edx,BYTE PTR [r10+r11*4+0x1]"),
                           (8, "movzx edi,BYTE PTR [rdi+r11*4+0x1]"),
                           (5, "mov QWORD PTR [rsp+0x88],r11"),
                           (7, "mov r11d,DWORD PTR [rdi+r11*4]")]:
            ops = rows + self.ops[4:]
            ops[index] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.inspect(ops)

    def test_spilled_width(self):
        rows = []
        for i in range(4):
            state = f"QWORD PTR [rsp+{128 + i * 8:#x}]"
            rows.extend([f"mov rax,{state}", "mov eax,DWORD PTR [rdi+rax*4]",
                         f"mov rcx,{state}", "movzx r8d,BYTE PTR [rdi+rcx*4+0x1]",
                         f"mov {state},rax", f"shr {state},0x10"])
        self.assertEqual(self.inspect(rows + self.ops[4:])["literal_sites"], [1, 7, 13, 19])
        for i, change in [(2, "mov rcx,QWORD PTR [rsp+0x88]"), (2, "mov rcx,rax"),
                          (3, "movzx r8d,BYTE PTR [rdi+rax*4+0x1]"),
                          (4, "mov QWORD PTR [rsp+0x80],rcx"),
                          (5, "shr QWORD PTR [rsp+0x88],0x10"),
                          (5, "shr QWORD PTR [rsp+0x80],0x8"),
                          (6, "mov rax,QWORD PTR [rsp+0x80]")]:
            bad = rows + self.ops[4:]
            bad[i] = change
            with self.subTest(i=i, change=change), self.assertRaises(ValueError):
                self.inspect(bad)

    def test_zero_displacement(self):
        ops = [op.replace("r9+r8*8", "rbp+r8*8") for op in self.ops]
        self.assertEqual(self.inspect(ops), self.inspect(
            [op.replace("rbp+r8*8]", "rbp+r8*8+0x0]") for op in ops]))
        with self.assertRaises(ValueError):
            self.inspect([op.replace("rbp+r8*8]", "rbp+r8*8+0x1]") for op in ops])

    def test_bit_reads_in_either_machine_order(self):
        swapped = self.ops[5:] + self.ops[:5]
        info = self.inspect(swapped)
        self.assertEqual(info["literal_sites"], [13, 14, 15, 16])
        self.assertEqual(info["command_sites"], list(range(6)) + list(range(7, 13)))
        with self.assertRaises(ValueError):
            self.inspect(self.ops[5:] + self.ops[5:])

    def test_literal_pointer_lifetime(self):
        for position in (1, 2, 3):
            for write in ("mov rdi,QWORD PTR [rsp+0x80]", "mov edi,ecx", "mov dil,cl",
                          "shr rdi,0x8", "xchg rcx,rdi"):
                with self.subTest(position=position, write=write), self.assertRaises(ValueError):
                    self.inspect(self.ops[:position] + [write] + self.ops[position:])
        for i in range(4):
            ops = self.ops.copy()
            ops[i] = ops[i].replace("ecx,", "edi,")
            if i == 3:
                self.inspect(ops)
            else:
                with self.assertRaisesRegex(ValueError, "pointer overwritten"):
                    self.inspect(ops)

    def test_four_live_literal_indices(self):
        rows = self.ops[:4]
        # Loading from the same stack slot through a different register
        # is still a duplicate. Also try a direct copy and a partial write.
        for i in (1, 2, 3):
            for change in (f"mov r{8+i},r8", f"mov r{8+i}d,r8d", f"shr r{8+i},0x1",
                           f"mov r{8+i},QWORD PTR [rsp+0x88]"):
                ops = ["mov r8,QWORD PTR [rsp+0x88]"] + self.ops[:i] + [change] + self.ops[i:]
                with self.subTest(i=i, op=change), self.assertRaisesRegex(ValueError, "literal index"):
                    self.inspect(ops)
        with self.assertRaisesRegex(ValueError, "literal index"):
            self.inspect([rows[0]] * 4 + self.ops[4:])
        reloads = [s for i, row in enumerate(rows) for s in
                   (f"mov r8,QWORD PTR [rsp+{128 + 8 * i:#x}]", row.replace(f"r{8+i}*", "r8*"))]
        self.assertEqual(self.inspect(reloads + self.ops[4:])["literal_sites"], [1, 3, 5, 7])

    def test_early_index_and_table_aliases(self):
        for source in ("r8", "rdi", "rsp"):
            for gap in ([], ["add rbx,0x1"]):
                with self.subTest(source=source, gap=gap), self.assertRaisesRegex(ValueError, "literal index"):
                    self.inspect([f"mov r9,{source}", *gap, *self.ops])
        with self.assertRaisesRegex(ValueError, "literal index"):
            self.inspect(["mov rdi,QWORD PTR [rsp+0x88]", "mov r8,QWORD PTR [rsp+0x88]", *self.ops])
        with self.assertRaisesRegex(ValueError, "duplicate command row"):
            self.inspect(self.ops[:5] + ["mov r10,r9", "add rbx,0x1"] + self.ops[5:])

    def test_command_fields(self):
        # The full path has no more forks after loading the word.
        for i in range(12, 18):
            for branch in ("je 32 <other>", "jne d <skip>", "jmp 9 <loop>"):
                with self.subTest(site=i, branch=branch), self.assertRaises(ValueError):
                    self.inspect(self.ops[:i] + [branch] + self.ops[i:])
        for i, old, new in [(5, "BYTE", "WORD"), (8, "WORD", "BYTE"),
                            (12, "DWORD", "WORD"), (13, "BYTE", "WORD"),
                            (5, "0x6", "0x7"), (9, "0x4", "0x6"), (13, "0x7", "0x6"),
                            (8, "movzx", "mov"), (12, "mov", "movzx")]:
            ops = self.ops.copy()
            self.assertIn(old, ops[i])
            ops[i] = ops[i].replace(old, new)
            with self.subTest(site=i, wrong=new), self.assertRaises(ValueError):
                self.inspect(ops)
        for i in (5, 8, 12, 13):
            for old, new in (("r8*", "r14*"), ("r9+", "r14+")):
                ops = self.ops.copy()
                self.assertIn(old, ops[i])
                ops[i] = ops[i].replace(old, new)
                with self.subTest(site=i, old=old), self.assertRaisesRegex(ValueError, "mismatched"):
                    self.inspect(ops)

    def test_outlined_literal_window(self):
        from checks.wide_audit import compact_tables

        def inspect(ops):
            body = [(f"{i:x}", op) for i, op in enumerate(ops)]
            return compact_tables({self.root: body}, self.root)

        # The four decoy rows inside the exact reader cannot reach the
        # load. Only the branch from the 64-bit check enters block b.
        rows = self.ops[:4]
        ops = rows + ["cmp rdx,0x40", "jae b <decoder+0xb>"] + rows + [
            "jmp 0 <decoder>", "lea r10,[rdx+0x7]", "shr r10,0x3"] + self.ops[4:]
        self.assertEqual(inspect(ops)["literal_sites"], ["0", "1", "2", "3"])
        spilled = ops.copy()
        spilled[4] = "cmp QWORD PTR [rsp+0x1f8],0x40"
        spilled.insert(11, "mov rdx,QWORD PTR [rsp+0x1f8]")
        self.assertEqual(inspect(spilled)["literal_sites"], ["0", "1", "2", "3"])
        for wrong in ("mov rdx,QWORD PTR [rsp+0x1f0]", "mov r11,QWORD PTR [rsp+0x1f8]"):
            spilled[11] = wrong
            with self.assertRaises(ValueError):
                inspect(spilled)
        for i, wrong in [(1, "nop"), (4, "cmp rdx,0x3f"), (5, "jb b <decoder+0xb>"),
                         (5, "jae c <decoder+0xc>"), (6, "je b <decoder+0xb>"),
                         (7, "jne 2 <decoder+0x2>"), (10, "nop"), (10, "call 0 <helper>")]:
            with self.subTest(i=i, wrong=wrong), self.assertRaises(ValueError):
                bad = ops.copy()
                bad[i] = wrong
                inspect(bad)
        returning = ops.copy()
        returning[6:11] = ["nop"] * 4 + ["call 0 <helper>"]
        with self.assertRaisesRegex(ValueError, "missing four-byte literal rows"):
            inspect(returning)

    def test_missing_load(self):
        for i in range(len(self.ops)):
            with self.subTest(site=i), self.assertRaises(ValueError):
                self.inspect(self.ops[:i] + self.ops[i+1:], unrelated=list(enumerate(self.ops)))

    def test_expanded_table(self):
        for symbol in ("dictionary::read", "tables::scalar", "tables::reference",
                       "tables::construct", "tables::direct_run", "tables::split_run"):
            with self.subTest(symbol=symbol), self.assertRaisesRegex(ValueError, "expanded table"):
                self.inspect(self.ops, **{symbol: []})
        for op in ("lea rcx,[rax+rax*4]", "mov edi,0xa000"):
            with self.subTest(op=op), self.assertRaisesRegex(ValueError, "expanded row"):
                self.inspect([op] + self.ops)

    def test_wrong_stride(self):
        for i in (0, 6, 9, 12, 13):
            ops = self.ops.copy()
            before, after = ("*4", "*8") if i == 0 else ("*8", "*4")
            self.assertIn(before, ops[i])
            ops[i] = ops[i].replace(before, after)
            with self.subTest(site=i), self.assertRaises(ValueError):
                self.inspect(ops)

    def test_reloaded_command_index(self):
        save = "mov QWORD PTR [rsp+0x80],r8"
        load = "mov rax,QWORD PTR [rsp+0x80]"
        extra = self.ops[13].replace("r8*", "rax*")
        prefix = self.ops[:5] + [save] + self.ops[5:13]
        self.inspect(prefix + [load, extra] + self.ops[14:])
        for change in ("add rsp,0x8", "sub rsp,0x8", "lea rsp,[rsp+0x8]", "mov esp,eax",
                       "mov QWORD PTR [rsp+0x81],rax"):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "unknown command"):
                self.inspect(prefix + [change, load, extra] + self.ops[14:])
        for change in ("mov eax,0x1", "mov rax,QWORD PTR [rsp+0x88]",
                       "mov QWORD PTR [rsp+0x80],rax", "call 0 <other>"):
            path = [change, load] if change.startswith("mov QWORD") else [load, change]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.inspect(prefix + path + [extra] + self.ops[14:])

    def test_command_register_writes(self):
        for change in ("add r8b,0x1", "mov r8b,0x0", "add r8w,0x1", "mov r9w,0x0",
                       "mov r15b,0x0", "mov r15w,0x0", "add r8d,0x1", "mov r9d,0x0",
                       "mov r8,r9", "call 0 <helper>"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.inspect(self.ops[:12] + [change] + self.ops[12:])


class OrderedChecks(unittest.TestCase):
    def command(self, replace=None, outline=False, extra=None):
        from checks.command_audit import fallback
        insns = [
            "mov r10,QWORD PTR [rsp+0x18]",
            "mov r8,QWORD PTR [r13+r10*8+0x0]",
            "mov r10d,DWORD PTR [r13+r10*8+0x4]",
            "mov r10,QWORD PTR [rsp+0x20]",
            "mov r11,QWORD PTR [r13+r10*8+0x200]",
            "mov QWORD PTR [rsp+0x88],r11",
            "mov r10d,DWORD PTR [r13+r10*8+0x204]",
            "mov rdi,QWORD PTR [rsp+0x28]",
            "mov r9,QWORD PTR [r13+rdi*8+0x400]",
            "mov edi,DWORD PTR [r13+rdi*8+0x404]",
            "je 40 <skip>",
            "lea r11,[rcx-0x40]",
            "cmp r11,0x40",
            "jb 40 <skip>",
        ]
        edges = {}
        if outline:
            insns[-1:] = ["jae 10 <word>", "call 55 <exact>", "jmp 40 <skip>"]
            edges["10"] = [13]
        insns.extend(["lea r10,[rcx+0x7]", "shr r10,0x3", "lea r11,[r10*8+0x0]",
                      "sub r11,rcx", "mov rdx,QWORD PTR [rsp+0x68]",
                      "shlx r11,QWORD PTR [rdx+r10*1-0x8],r11"])
        if replace:
            insns[replace[0]] = replace[1]
        if extra:
            edges.setdefault(extra, []).append(90)
        return fallback([(f"{i:x}", op) for i, op in enumerate(insns)], len(insns) - 1, edges)

    def test_fallback(self):
        for outline in (False, True):
            self.assertEqual(self.command(outline=outline), list("124689"))
            for mutation in [
                (1, "mov r8,QWORD PTR [r13+r10*4]"),
                (2, "mov r10d,DWORD PTR [r13+r11*8+0x4]"),
                (3, "mov r10,QWORD PTR [rsp+0x18]"),
                (5, "mov r10d,0x0"), (5, "mov r13d,0x0"), (5, "call 30 <other>"),
                (6, "mov r10d,DWORD PTR [r13+r10*8+0x200]"),
                (9, "mov edi,DWORD PTR [r12+rdi*8+0x404]"),
                (11, "lea r11,[r8-0x40]"), (12, "cmp r11,0x3f"), (13, "jmp 40 <skip>"),
            ]:
                with self.subTest(mutation=mutation, outline=outline), self.assertRaises(ValueError):
                    self.command(mutation, outline)
            for addr in ("2", "8", "c", "10"):
                with self.assertRaises(ValueError):
                    self.command(outline=outline, extra=addr)

    def test_pending_command_state(self):
        for outline in (False, True):
            for op in (
                "mov QWORD PTR [rsp+0x28],r11",
                "mov QWORD PTR [rsp+0x27],r11",
                "mov QWORD PTR [rsp+0x2f],r11",
                "mov BYTE PTR [rsp+0x29],al",
                "add rsp,0x8", "mov esp,eax", "push rax", "pop rax",
                "mov r10b,0x0", "mov r10w,0x0", "mov r13b,0x0", "mov r13w,0x0",
            ):
                with self.subTest(op=op, outline=outline), self.assertRaises(ValueError):
                    self.command((5, op), outline)
            # Both earlier state words have been consumed by the time this store runs.
            for offset in ("18", "20", "30"):
                self.command((5, f"mov QWORD PTR [rsp+0x{offset}],r11"), outline)

    def test_store_order(self):
        from checks.command_audit import STORES, sites
        body = [(f"{i:x}", op) for i, op in enumerate(STORES, 1)]
        self.assertEqual(sites(body), [1, 2, 3, 4])
        for bad in (body[:-1], body + body[:1]):
            with self.assertRaises(ValueError):
                sites(bad)
        with self.assertRaises(ValueError):
            sites([(pc, op) for (pc, _), op in zip(body, reversed(STORES))])


class ShortTransferChecks(unittest.TestCase):
    def test_literal_reusing_dead_register_is_not_a_match(self):
        from checks.wide_audit import short_transfers
        # Both copies have independent source and destination pointers.
        # In the first pair the destination replaces the old source in rax.
        ops = ["vmovups xmm0,XMMWORD PTR [rax+r13*1]",
               "mov rax,QWORD PTR [rsp+0x1f0]",
               "vmovups XMMWORD PTR [rax+r9*1],xmm0",
               "vmovups xmm0,XMMWORD PTR [rdi+r13*1]",
               "mov rcx,QWORD PTR [rsp+0x1f0]",
               "vmovups XMMWORD PTR [rcx+r9*1],xmm0"]
        with self.assertRaisesRegex(ValueError, "ambiguous short literal"):
            short_transfers(list(enumerate(ops)))

    snapshot = ["vmovups xmm1,XMMWORD PTR [rdx+r10*1]",
                "vmovups xmm0,XMMWORD PTR [rdx+r10*1+0x10]",
                "vmovups XMMWORD PTR [rdx+rax*1],xmm1",
                "vmovups XMMWORD PTR [rdx+rax*1+0x10],xmm0"]

    @staticmethod
    def widen(ops):
        return [op.replace("xmm", "ymm").replace("XMM", "YMM").replace("0x10", "0x20") for op in ops]

    def test_snapshot(self):
        from checks.wide_audit import match_snapshot
        for width in (32, 64):
            pair = self.snapshot if width == 32 else self.widen(self.snapshot)
            body = list(enumerate(pair))
            self.assertEqual(match_snapshot(body, width), body)
            with self.assertRaises(ValueError):
                match_snapshot(body, 96 - width)
            bad = [pair + pair, [pair[j] for j in (0, 2, 1, 3)]]
            for j, old, new in [(1, "r10", "r8"), (3, "rax", "r8"), (1, "mm0", "mm1"),
                                (2, "mm1", "mm0"), (3, f"{width // 2:#x}", "0x8")]:
                changed = pair.copy()
                changed[j] = changed[j].replace(old, new)
                bad.append(changed)
            bad.append([op.replace("r10", "rax") for op in pair])
            bad.append([op.replace("r10", "r10d") for op in pair])
            for ops in bad:
                with self.subTest(width=width, ops=ops), self.assertRaises(ValueError):
                    match_snapshot(list(enumerate(ops)), width)

    def test_short_transfer_sites(self):
        from checks.wide_audit import short_paths, short_transfers
        ops = ["vmovups xmm0,XMMWORD PTR [rdi+rax*1]",
               "mov r11,QWORD PTR [rsp+0x188]",
               "vmovups XMMWORD PTR [r11+r10*1],xmm0",
               "vmovups xmm0,XMMWORD PTR [r11+r10*1]",
               "vmovups XMMWORD PTR [r11+rbp*1],xmm0"]
        self.assertEqual(set(short_transfers(list(enumerate(ops)))), {"literal", "match"})
        with self.assertRaisesRegex(ValueError, "onto itself"):
            copy = ops[:-1] + [ops[-1].replace("rbp", "r10")]
            short_transfers(list(enumerate(copy)))
        ops += self.snapshot + self.widen(self.snapshot)
        region = ops[:9] + ops[:3] + ops[9:]
        pair = region + ["window", "window"] + region
        found = short_paths(list(enumerate(pair)), (16, 17))
        self.assertEqual(set(found), {"lzvn", "fse"})
        for site in found.values():
            self.assertEqual(set(site), {"literal", "long_literal", "match", "match32", "match64"})
        for i in (0, 3, 5, 9, 12, 18, 21, 23, 27, 30):
            bad = pair.copy()
            bad[i] = "nop"
            with self.assertRaises(ValueError):
                short_paths(list(enumerate(bad)), (16, 17))
        for position, replacement in [(0, "nop"), (1, "call 1234 <memmove>"),
                                      (3, ops[3].replace("xmm0", "xmm1")), (4, "nop")]:
            variant = ops.copy()
            variant[position] = replacement
            with self.subTest(position=position), self.assertRaises(ValueError):
                short_transfers(list(enumerate(variant)))
