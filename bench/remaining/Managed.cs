global using System;
global using System.IO;
global using System.Linq;
global using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.CompilerServices;

// Same LBT1 protocol as the native drivers. Pin the arrays before aligning them.
sealed class Buffer {
    public readonly byte[] Data;
    public readonly int Start, Size;
    public int Result = -1;
    public Span<byte> View => Data.AsSpan(Start, Size);
    public unsafe Buffer(int size, int offset) {
        Data = GC.AllocateArray<byte>(size + 191, pinned: true);
        Data.AsSpan().Fill(0xda);
        fixed (byte* p = Data) Start = 64 + ((offset - (int)(nuint)p) & 63);
        Size = size;
    }
    public bool Intact() => !Data.AsSpan(0, Start).ContainsAnyExcept((byte)0xda) &&
        !Data.AsSpan(Start + Size).ContainsAnyExcept((byte)0xda);
}

static class Driver {
    [MethodImpl(MethodImplOptions.NoInlining)]
    static int Decode(Buffer src, Buffer dst) {
#if HASHIDO
        return Apfs.Compression.Lzfse.Decode(src.View, dst.View);
#else
        using var input = new MemoryStream(src.Data, src.Start, src.Size, false);
        using var output = new MemoryStream(dst.Data, dst.Start, dst.Size, true);
        output.SetLength(0);
        FileFormat.Lzfse.LzfseStream.Decompress(input, output);
        output.Flush();
        return input.Position == input.Length ? checked((int)output.Length) : -1;
#endif
    }

    static int Main(string[] args) {
        try { return Run(File.ReadAllBytes(args.Single())); }
        catch (Exception) { return 4; }
    }

    static int Run(byte[] h) {
        if (h.Length < 24 || !h.AsSpan(0,4).SequenceEqual("LBT1"u8)) return 3;
        int mode = h[4], src = h[5], dst = h[6];
        int Word(int at) => BitConverter.ToInt32(h, at);
        int size = Word(8), n = Word(12), cap = Word(16), count = Word(20);
        int slots = count + (mode == 2 ? 0 : 1);
        if (mode > 4 || src > 63 || dst > 63 || h[7] != 0 || size < 1 || size > 8<<20 ||
            n < 1 || n > 8<<20 || cap < n || cap > (16<<20)+64 || count < 1 || count > 65536 ||
            (mode == 2 && count != 1) || slots*(cap+191L) > 128<<20 || h.Length != 24+size+n) return 3;
        var source = new Buffer(size, src);
        h.AsSpan(24,size).CopyTo(source.View);
        var raw = h.AsSpan(24+size);
        byte[] pattern = raw.ToArray();
        for (int i=0; i<n; i++) pattern[i] ^= 255;
        var outputs = new Buffer[slots];
        for (int i=0; i<slots; i++) {
            var slot = outputs[i] = new Buffer(cap, dst);
            pattern.CopyTo(slot.View);
            slot.View[n..].Fill(0xa5);
        }
        if (Stopwatch.Frequency != 1000000000) return 5;
        int[] prior = new int[3];
        if (mode != 2)
            for (int i=0; i<3; i++) prior[i] = Decode(source, outputs[count]);
        long begin = mode == 0 ? 0 : Stopwatch.GetTimestamp();
        if (mode == 4) {
            for (int i=0; i<count; i++) outputs[i].Result = outputs[i].Size;
        } else if (mode != 3) {
            for (int i=0; i<count; i++) outputs[i].Result = Decode(source, outputs[i]);
        }
        long ns = mode == 0 ? 0 : Stopwatch.GetTimestamp() - begin;
        if (mode != 0 && ns <= 0) return 5;
        if (!source.Intact() || !source.View.SequenceEqual(h.AsSpan(24,size))) return 4;
        if (mode != 2 && prior.Any(x => x != n)) return 4;
        for (int i=0; i<slots; i++) {
            bool blank = i<count && mode>=3;
            int expected = blank ? (mode == 4 ? cap : -1) : n;
            var slot = outputs[i];
            if ((i<count && slot.Result != expected) || !slot.Intact() ||
                !slot.View[..n].SequenceEqual(blank ? pattern : raw) ||
                (blank && slot.View[n..].ContainsAnyExcept((byte)0xa5))) return 4;
        }
        Console.WriteLine($"OK {ns} {src} {dst} {cap} {count}");
        return 0;
    }
}
