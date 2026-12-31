import Bytes
import BytesCompression

// One workspace per process. decompressAll starts a fresh stream for every call.
private final class Workspace {
    var decoder = LZFSEDecoder()
}

@_cdecl("bytes_create")
public func createWorkspace() -> UnsafeMutableRawPointer {
    Unmanaged.passRetained(Workspace()).toOpaque()
}

@_cdecl("bytes_destroy")
public func destroyWorkspace(_ opaque: UnsafeMutableRawPointer) {
    Unmanaged<Workspace>.fromOpaque(opaque).release()
}

@_cdecl("bytes_decode")
public func decompress(_ opaque: UnsafeMutableRawPointer, _ source: UnsafeRawPointer, _ size: Int,
                       _ dest: UnsafeMutableRawPointer, _ capacity: Int) -> Int {
    let owner = Unmanaged<Workspace>.fromOpaque(opaque).takeUnretainedValue()
    let input = RawSpan(_unsafeStart: source, byteCount: size)
    let buffer = UnsafeMutableRawBufferPointer(start: dest, count: capacity)
    do {
        let (written, consumed) = try buffer.withOutputRawSpan { output throws(BytesError) in
            try owner.decoder.decompressAll(input, into: &output)
        }
        return consumed == size ? written : -1
    } catch {
        return -1
    }
}
