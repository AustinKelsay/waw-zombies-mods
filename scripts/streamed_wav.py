"""RIFF wav checks for streamed sounds shipped in waw_gauntlet.iwd (Base Zombies ADR-0012, #281).

WaW 1.7 refuses a streamed wav whose file length disagrees with its RIFF header
(``### Invalid file (incorrect length) <path>``). The Mod Tools ``raw/sound`` copies of the
Wunderwaffe sounds carry junk after their RIFF body (7 bytes of ``0xFF``, or a 223/244-byte
tail), while the RIFF body itself is whole. The retail ``main/iw_*.iwd`` show what the engine
streams: every wav a streamed alias names is MS-ADPCM or PCM in a ``WAVE`` form (their 90 WMA files in
an ``XWMA`` form are all loaded or unreferenced). Each ends exactly at its RIFF length (the only
exceptions are padded to a 2,048-byte multiple), its chunks end exactly at the RIFF end, and its
``data`` chunk is a whole number of blocks. The engine also requires a PRIV descriptor
before the sample data, even for uncompressed mono PCM.

Pure logic: the build trims a staged wav to its RIFF length (``trim_to_riff_length``) and the
pre-link audit fails on any staged streamed wav with a ``streamed_wav_problems`` finding.
"""

from __future__ import annotations

import struct

# Form type -> the fmt tags the retail iwds stream in it (1 PCM, 2 MS-ADPCM). The retail iwds also hold 90 XWMA
# (WMA) files, but every alias that names one loads it; WaW refuses an XWMA file as a streamed sound (measured live
# on all four maps, #281), so XWMA is not a streamed format.
STREAMED_FORMATS: dict[bytes, frozenset[int]] = {
    b"WAVE": frozenset({0x0001, 0x0002}),
}
RIFF_HEADER_SIZE = 8  # "RIFF" + the length field; the length counts everything after it


def riff_length(data: bytes) -> int | None:
    """The file length the RIFF header declares (its length field + 8), or None if it is not RIFF."""
    if len(data) < 12 or data[:4] != b"RIFF":
        return None
    return struct.unpack_from("<I", data, 4)[0] + RIFF_HEADER_SIZE


def trim_to_riff_length(data: bytes) -> bytes:
    """``data`` cut to the length its RIFF header declares, dropping any trailing junk.

    A file that is not RIFF, or is shorter than its header says, is returned unchanged
    (the audit reports it).
    """
    declared = riff_length(data)
    if declared is None or len(data) <= declared:
        return data
    return data[:declared]


def streamed_wav_problems(data: bytes) -> list[str]:
    """Why the engine would refuse ``data`` as a streamed wav (empty when it looks like a retail one)."""
    declared = riff_length(data)
    if declared is None:
        return ["not a RIFF file"]
    form = data[8:12]
    if form not in STREAMED_FORMATS:
        return [f"RIFF form {form!r} is not WAVE (the engine streams no XWMA)"]
    problems: list[str] = []
    if declared != len(data):
        problems.append(f"RIFF length {declared} != file size {len(data)}")
    end = min(declared, len(data))
    pos = 12
    fmt_tag = block_align = channels = None
    data_len = None
    has_descriptor = False
    while pos + 8 <= end:
        chunk_id = data[pos:pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        body = pos + 8
        if body + size > end:
            problems.append(f"chunk {chunk_id!r} at {pos} runs {body + size - end} bytes past the RIFF end")
            break
        if chunk_id == b"fmt ":
            if size < 16:
                problems.append(f"fmt chunk is {size} bytes")
            else:
                fmt_tag, channels = struct.unpack_from("<HH", data, body)
                block_align = struct.unpack_from("<H", data, body + 12)[0]
        elif chunk_id == b"PRIV" and size:
            has_descriptor = True
        elif chunk_id == b"data":
            if not has_descriptor:
                problems.append("missing PRIV chunk before data")
            data_len = size
        pos = body + size + (size & 1)
    else:
        if pos != end:
            problems.append(f"chunks end at {pos}, not at the RIFF end {end}")
    if fmt_tag is None:
        problems.append("no fmt chunk")
    elif fmt_tag not in STREAMED_FORMATS[form]:
        problems.append(f"format tag {fmt_tag:#x} is not streamed in a {form.decode('ascii')} file")
    elif channels not in (1, 2):
        problems.append(f"{channels} channels")
    if data_len is None:
        problems.append("no data chunk")
    elif not data_len:
        problems.append("empty data chunk")
    elif block_align and data_len % block_align:
        problems.append(f"data chunk ({data_len} bytes) is not a whole number of {block_align}-byte blocks")
    return problems
