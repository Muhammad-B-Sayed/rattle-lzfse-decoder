import com.K1rAQu.Machlator.Lzfse
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Arrays
import kotlin.system.exitProcess

// The launcher selects HotSpot with 64-byte objects and a 16-byte byte-array header.
private class Slot(@JvmField val cap: Int, offset: Int) {
    @JvmField val start = 112 + offset
    @JvmField val data = ByteArray(start + cap) { 0xda.toByte() }
    fun valid(want: ByteArray): Boolean =
        (0 until start).all { data[it] == 0xda.toByte() } &&
        Arrays.equals(data, start, start + want.size, want, 0, want.size)
}

private fun decode(src: Slot, dst: Slot) =
    Lzfse.decode(src.data, src.start, src.cap, dst.data, dst.start)

private fun stamp(): Long = System.nanoTime()

private fun run(h: ByteArray): Int {
    if (h.size < 24 || String(h, 0, 4) != "LBT1") return 3
    val b = ByteBuffer.wrap(h).order(ByteOrder.LITTLE_ENDIAN)
    val mode = b.get(4).toInt()
    val src = b.get(5).toInt()
    val dst = b.get(6).toInt()
    val size = b.getInt(8)
    val n = b.getInt(12)
    val cap = b.getInt(16)
    val count = b.getInt(20)
    val slots = if (mode == 2) count else count+1
    if (mode !in 0..4 || src !in 0..63 || dst !in 0..63 || b.get(7).toInt()!=0 ||
        size !in 1..8388608 || n !in 1..8388608 || cap !in n..16777280 ||
        count !in 1..65536 || (mode == 2 && count != 1) ||
        slots * (cap+191L) > 134217728 || h.size != 24+size+n) return 3
    val original = h.copyOfRange(24,24+size)
    val input = Slot(size,src)
    original.copyInto(input.data, input.start)
    val raw = h.copyOfRange(24+size,h.size)
    val pattern = ByteArray(n) { raw[it].toInt().inv().toByte() }
    val out = Array(slots) {
        Slot(cap,dst).also {
            pattern.copyInto(it.data,it.start)
            it.data.fill(0xa5.toByte(),it.start+n)
        }
    }
    val prior = IntArray(3)
    val results = IntArray(count) { -1 }
    // Resolve the clock before warmup. No decoder or output slot is touched here.
    if (mode != 0) stamp()
    if (mode != 2) for (i in prior.indices) prior[i] = decode(input,out[count])
    val begin = if (mode != 0) stamp() else 0L
    if (mode == 4) {
        for (i in 0 until count) results[i] = out[i].cap
    } else if (mode != 3) {
        for (i in 0 until count) results[i] = decode(input,out[i])
    }
    val ns = if (mode != 0) stamp()-begin else 0L
    if (mode != 0 && ns <= 0) return 5
    if (!input.valid(original) || (mode != 2 && prior.any { it != n })) return 4
    for (i in out.indices) {
        val blank = i<count && mode>=3
        val wanted = if (!blank) n else if (mode == 4) cap else -1
        val slot = out[i]
        if (i<count && results[i] != wanted || !slot.valid(if (blank) pattern else raw)) return 4
        if (blank && (slot.start+n until slot.data.size).any { slot.data[it] != 0xa5.toByte() }) return 4
    }
    println("OK $ns $src $dst $cap $count")
    return 0
}
fun main(args: Array<String>) {
    exitProcess(try { run(File(args.single()).readBytes()) } catch (_: Exception) { 4 })
}
