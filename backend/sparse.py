"""Read a bounded subset of COLMAP's point records. Never send camera tracks."""
import math
import struct

HEADER = struct.Struct("<QdddBBBdQ")


def sample(path, budget=10000):
    result = []
    with path.open('rb') as f:
        count, = struct.unpack("<Q", f.read(8))
        if count > 5_000_000:
            raise ValueError("unexpected point count")
        stride = max(1, math.ceil(count / budget))
        for i in range(count):
            _, x, y, z, r, g, b, _, length = HEADER.unpack(f.read(HEADER.size))
            if length > 100_000:
                raise ValueError("invalid track")
            if i % stride == 0 and all(map(math.isfinite, (x,y,z))):
                result.append([round(x,6),round(y,6),round(z,6),r,g,b])
            f.seek(length * 8, 1)
        if f.tell() != path.stat().st_size:
            raise ValueError("truncated")
    return result
