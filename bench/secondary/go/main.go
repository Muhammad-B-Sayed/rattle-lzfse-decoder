// Independent Go adapter for the pinned APFS package. No filesystem work inside the interval.
package main

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"os"
	"runtime"
	"time"
	"unsafe"

	codec "github.com/deploymenttheory/go-apfs-v2/pkg/compression/lzfse"
)

type slot struct {
	base, data    []byte
	start, result int
}

func addr(p []byte) int { return int(uintptr(unsafe.Pointer(unsafe.SliceData(p))) % 64) }
func prepare(n, offset int) slot {
	base := bytes.Repeat([]byte{0xda}, n+191)
	start := 64 + ((offset + 64 - addr(base)) % 64)
	return slot{base, base[start : start+n : start+n], start, -1}
}
func (s *slot) valid(offset int) bool {
	if addr(s.data) != offset {
		return false
	}
	for _, part := range [][]byte{s.base[:s.start], s.base[s.start+len(s.data):]} {
		for _, b := range part {
			if b != 0xda {
				return false
			}
		}
	}
	return true
}

//go:noinline
func decode(dst, src []byte) int {
	n, err := codec.DecompressInto(dst, src)
	if err != nil {
		return -1
	}
	return n
}
func run() int {
	if len(os.Args) != 2 {
		return 2
	}
	data, err := os.ReadFile(os.Args[1])
	if err != nil || len(data) < 24 || string(data[:4]) != "LBT1" {
		return 3
	}
	word := func(i int) int { return int(binary.LittleEndian.Uint32(data[i : i+4])) }
	size, n, capacity, count := word(8), word(12), word(16), word(20)
	mode, src, dst := data[4], int(data[5]), int(data[6])
	slots := count
	if mode != 2 {
		slots++
	}
	if mode > 4 || src >= 64 || dst >= 64 || data[7] != 0 || size < 1 || size > 8<<20 || n < 1 || n > 8<<20 ||
		capacity < n || capacity > (16<<20)+64 || count < 1 || count > 65536 || (mode == 2 && count != 1) ||
		slots*(capacity+191) > 128<<20 || len(data) != 24+size+n {
		return 3
	}
	input := prepare(size, src)
	copy(input.data, data[24:24+size])
	raw := data[24+size:]
	pattern := make([]byte, n)
	for i, b := range raw {
		pattern[i] = ^b
	}
	out := make([]slot, slots)
	for i := range out {
		out[i] = prepare(capacity, dst)
		copy(out[i].data, pattern)
		for j := n; j < capacity; j++ {
			out[i].data[j] = 0xa5
		}
	}
	var prior [3]int
	if mode != 2 {
		for i := range prior {
			prior[i] = decode(out[count].data, input.data)
		}
	}
	var before time.Time
	if mode != 0 {
		before = time.Now()
	}
	if mode == 4 {
		for i := 0; i < count; i++ {
			out[i].result = len(out[i].data)
		}
	} else if mode != 3 {
		for i := 0; i < count; i++ {
			out[i].result = decode(out[i].data, input.data)
		}
	}
	var elapsed int64
	if mode != 0 {
		elapsed = time.Since(before).Nanoseconds()
		if elapsed <= 0 {
			return 5
		}
	}
	if !input.valid(src) || !bytes.Equal(input.data, data[24:24+size]) {
		return 4
	}
	if mode != 2 && prior != [3]int{n, n, n} {
		return 4
	}
	for i, s := range out {
		want, wantN := raw, n
		if i < count && mode >= 3 {
			want = pattern
			wantN = -1
			if mode == 4 {
				wantN = capacity
			}
			for _, v := range s.data[n:] {
				if v != 0xa5 {
					return 4
				}
			}
		}
		if (i < count && s.result != wantN) || !s.valid(dst) || !bytes.Equal(s.data[:n], want) {
			return 4
		}
	}
	fmt.Printf("OK %d %d %d %d %d\n", elapsed, src, dst, capacity, count)
	return 0
}
func main() { runtime.GOMAXPROCS(1); runtime.LockOSThread(); os.Exit(run()) }
