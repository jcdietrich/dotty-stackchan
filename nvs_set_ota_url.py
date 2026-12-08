#!/usr/bin/env python3
"""
ESP32 NVS binary editor — in-place modification of ota_url.
Parses raw NVS flash dump, finds 'wifi/ota_url', updates the string data,
recalculates CRCs. Preserves all other entries.

Usage:
  python3 nvs_set_ota_url.py <nvs_binary> <new_url>
  python3 nvs_set_ota_url.py read <nvs_binary>       # read-only dump
"""

import struct
import zlib
import sys

PAGE_SIZE = 4096
FIRST_ENTRY_OFFSET = 64
ENTRY_SIZE = 32
MAX_ENTRIES = 126

PAGE_ACTIVE = 0xFFFFFFFE
PAGE_FULL = 0xFFFFFFFC
PAGE_EMPTY = 0xFFFFFFFF

TYPE_U8 = 0x01
TYPE_SZ = 0x21
TYPE_BLOB = 0x41
TYPE_BLOB_DATA = 0x42
TYPE_BLOB_IDX = 0x48

TYPE_NAMES = {
    0x01: "U8", 0x11: "I8", 0x02: "U16", 0x12: "I16",
    0x04: "U32", 0x14: "I32", 0x08: "U64", 0x18: "I64",
    0x21: "SZ", 0x41: "BLOB", 0x42: "BLOB_DATA", 0x48: "BLOB_IDX",
}


STATE_ERASED = 0x00
STATE_WRITTEN = 0x02
STATE_EMPTY = 0x03


def entry_state(bitmap, idx):
    """Return 2-bit entry state from 32-byte bitmap."""
    byte_idx = idx // 4
    bit_pos = (idx % 4) * 2
    if byte_idx >= len(bitmap):
        return 0
    return (bitmap[byte_idx] >> bit_pos) & 0x03


def set_entry_state(data, page_offset, idx, state):
    """Set 2-bit entry state in the 32-byte bitmap of a page."""
    byte_off = page_offset + 32 + (idx // 4)
    bit_pos = (idx % 4) * 2
    data[byte_off] = (data[byte_off] & ~(0x03 << bit_pos)) | ((state & 0x03) << bit_pos)


def dump_binary(data):
    """Parse and print all entries in an NVS binary."""
    offset = 0
    page_num = 0
    ns_names = {}  # namespace_id -> name

    while offset < len(data):
        page_data = data[offset:offset + PAGE_SIZE]
        if len(page_data) < PAGE_SIZE:
            print(f"  (incomplete page at offset 0x{offset:x})")
            break

        state = struct.unpack('<I', page_data[0:4])[0]
        seq_num = struct.unpack('<I', page_data[4:8])[0]
        ver = page_data[8]
        hdr_crc = struct.unpack('<I', page_data[28:32])[0]

        state_name = {PAGE_ACTIVE: "ACTIVE", PAGE_FULL: "FULL",
                       PAGE_EMPTY: "EMPTY"}.get(state, f"0x{state:08X}")

        print(f"\nPage {page_num} @ 0x{offset:x}: {state_name} seq={seq_num} "
              f"ver={'V1' if ver==0xFF else 'V2' if ver==0xFE else f'0x{ver:02X}'}")

        if state == PAGE_EMPTY:
            offset += PAGE_SIZE
            page_num += 1
            continue

        bitmap = bytes(page_data[32:64])
        entry_idx = 0
        while entry_idx < MAX_ENTRIES:
            state_val = entry_state(bitmap, entry_idx)
            if state_val != STATE_WRITTEN:  # not Written
                if state_val == STATE_ERASED:
                    pass  # Erased — skip silently
                entry_idx += 1
                continue

            eo = offset + FIRST_ENTRY_OFFSET + entry_idx * ENTRY_SIZE
            ns = data[eo]
            etype = data[eo + 1]
            span = data[eo + 2]
            chunk = data[eo + 3]
            ecrc = struct.unpack('<I', data[eo + 4:eo + 8])[0]
            key_raw = bytes(data[eo + 8:eo + 24])
            key = key_raw.rstrip(b'\x00').decode('utf-8', errors='replace')

            if ns == 0 and etype == TYPE_U8:
                # Namespace definition
                ns_id = struct.unpack('<B', bytes([data[eo + 24]]))[0]
                ns_names[ns_id] = key
                print(f"  NS {ns_id}: '{key}'")
            elif etype == TYPE_SZ:
                dl = struct.unpack('<H', data[eo + 24:eo + 26])[0]
                dcrc = struct.unpack('<I', data[eo + 28:eo + 32])[0]
                # Read string data from subsequent entries
                if span > 1:
                    data_start = offset + FIRST_ENTRY_OFFSET + (entry_idx + 1) * ENTRY_SIZE
                    data_end = data_start + (span - 1) * ENTRY_SIZE
                    raw = bytes(data[data_start:data_end])
                    val = raw[:dl].rstrip(b'\x00').decode('utf-8', errors='replace')
                else:
                    val = ""
                ns_name = ns_names.get(ns, f"ns{ns}")
                print(f"  [{entry_idx:3d}] {ns_name}:{key} = '{val}'  "
                      f"(type=SZ span={span} len={dl})")
            elif etype in (TYPE_BLOB, TYPE_BLOB_DATA, TYPE_BLOB_IDX):
                ns_name = ns_names.get(ns, f"ns{ns}")
                dl = struct.unpack('<H', data[eo + 24:eo + 26])[0] if span > 1 else 0
                print(f"  [{entry_idx:3d}] {ns_name}:{key}  "
                      f"(type={TYPE_NAMES.get(etype, hex(etype))} span={span} len={dl})")
            else:
                ns_name = ns_names.get(ns, f"ns{ns}")
                print(f"  [{entry_idx:3d}] {ns_name}:{key}  "
                      f"(type={TYPE_NAMES.get(etype, hex(etype))} span={span})")

            entry_idx += span if span > 0 else 1

        offset += PAGE_SIZE
        page_num += 1


def modify_ota_url(binary, new_url):
    data = bytearray(binary)
    modified = False
    ota_url_page_offset = None
    ota_url_entry_idx = None
    ns_id_wifi = None

    # First pass: find namespace IDs
    offset = 0
    while offset < len(data):
        state = struct.unpack('<I', data[offset:offset + 4])[0]
        if state in (PAGE_ACTIVE, PAGE_FULL):
            page_data = data[offset:offset + PAGE_SIZE]
            bitmap = bytes(page_data[32:64])
            entry_idx = 0
            while entry_idx < MAX_ENTRIES:
                if entry_state(bitmap, entry_idx) == STATE_WRITTEN:
                    eo = offset + FIRST_ENTRY_OFFSET + entry_idx * ENTRY_SIZE
                    ns = data[eo]
                    etype = data[eo + 1]
                    key_raw = bytes(data[eo + 8:eo + 24])
                    key = key_raw.rstrip(b'\x00').decode('utf-8', errors='replace')
                    if ns == 0 and etype == TYPE_U8 and key == "wifi":
                        ns_id_wifi = struct.unpack('<B', bytes([data[eo + 24]]))[0]
                        break
                entry_idx += 1
            if ns_id_wifi:
                break
        offset += PAGE_SIZE

    if ns_id_wifi is None:
        print("Error: 'wifi' namespace not found in NVS")
        return None

    # Second pass: find and modify ota_url
    offset = 0
    while offset < len(data):
        state = struct.unpack('<I', data[offset:offset + 4])[0]
        if state in (PAGE_ACTIVE, PAGE_FULL):
            page_data = data[offset:offset + PAGE_SIZE]
            bitmap = bytes(page_data[32:64])
            entry_idx = 0
            while entry_idx < MAX_ENTRIES:
                if entry_state(bitmap, entry_idx) != STATE_WRITTEN:
                    entry_idx += 1
                    continue
                eo = offset + FIRST_ENTRY_OFFSET + entry_idx * ENTRY_SIZE
                ns = data[eo]
                etype = data[eo + 1]
                entry_span = data[eo + 2]  # renamed to avoid unbound lint
                key_raw = bytes(data[eo + 8:eo + 24])
                key = key_raw.rstrip(b'\x00').decode('utf-8', errors='replace')

                if ns == ns_id_wifi and etype == TYPE_SZ and key == "ota_url":
                    old_data_len = struct.unpack('<H', data[eo + 24:eo + 26])[0]
                    new_value_bytes = new_url.encode('utf-8') + b'\x00'
                    new_data_len = len(new_value_bytes)

                    max_data = (entry_span - 1) * ENTRY_SIZE
                    if new_data_len > max_data:
                        print(f"Error: New URL too long ({new_data_len} bytes, ",
                              f"exceeds span={entry_span} max {max_data})")
                        return None

                    # 1. Update data length in entry header
                    struct.pack_into('<H', data, eo + 24, new_data_len)

                    # 2. Write new string data (0xFF-padded per ESP-IDF NVS V2)
                    data_off = offset + FIRST_ENTRY_OFFSET + (entry_idx + 1) * ENTRY_SIZE
                    padded = new_value_bytes + b'\xff' * (max_data - new_data_len)
                    data[data_off:data_off + max_data] = padded

                    # 3. Recalculate data CRC (including null terminator)
                    new_data_crc = zlib.crc32(new_value_bytes, 0xFFFFFFFF) & 0xFFFFFFFF
                    struct.pack_into('<I', data, eo + 28, new_data_crc)

                    # 4. Recalculate entry header CRC ([0:4] + [8:32] = 28 bytes)
                    crc_buf = bytearray(28)
                    crc_buf[0:4] = data[eo:eo + 4]
                    crc_buf[4:28] = data[eo + 8:eo + 32]
                    new_entry_crc = zlib.crc32(bytes(crc_buf), 0xFFFFFFFF) & 0xFFFFFFFF
                    struct.pack_into('<I', data, eo + 4, new_entry_crc)

                    print(f"Updated ota_url: '{new_url}' ",
                          f"(len {old_data_len} -> {new_data_len} bytes, ",
                          f"span={entry_span}, page=0x{offset:x})")
                    modified = True
                    break
                entry_idx += entry_span if entry_span > 0 else 1
            if modified:
                break
        offset += PAGE_SIZE

    if not modified:
        # Insert new wifi/ota_url entry into the ACTIVE page's empty slots
        new_value_bytes = new_url.encode('utf-8') + b'\x00'
        new_data_len = len(new_value_bytes)
        data_slots = (new_data_len + ENTRY_SIZE - 1) // ENTRY_SIZE
        entry_span = 1 + data_slots

        offset = 0
        while offset < len(data):
            state = struct.unpack('<I', data[offset:offset + 4])[0]
            if state == PAGE_ACTIVE:
                bitmap = bytes(data[offset + 32:offset + 64])
                # Find first contiguous run of `entry_span` EMPTY slots
                run_start = None
                run_len = 0
                for idx in range(MAX_ENTRIES):
                    if entry_state(bitmap, idx) == STATE_EMPTY:
                        if run_start is None:
                            run_start = idx
                        run_len += 1
                        if run_len == entry_span:
                            break
                    else:
                        run_start = None
                        run_len = 0
                if run_start is not None and run_len == entry_span:
                    eo = offset + FIRST_ENTRY_OFFSET + run_start * ENTRY_SIZE
                    data_off = eo + ENTRY_SIZE
                    max_data = data_slots * ENTRY_SIZE

                    # Build 32-byte entry header (ESP-IDF NVS V2)
                    hdr = bytearray(32)
                    hdr[0] = ns_id_wifi
                    hdr[1] = TYPE_SZ
                    hdr[2] = entry_span
                    hdr[3] = 0xFF
                    key_bytes = b"ota_url"
                    hdr[8:8 + len(key_bytes)] = key_bytes
                    struct.pack_into('<H', hdr, 24, new_data_len)
                    hdr[26:28] = b'\xff\xff'
                    new_data_crc = zlib.crc32(new_value_bytes, 0xFFFFFFFF) & 0xFFFFFFFF
                    struct.pack_into('<I', hdr, 28, new_data_crc)
                    crc_buf = bytes(hdr[0:4]) + bytes(hdr[8:32])
                    new_entry_crc = zlib.crc32(crc_buf, 0xFFFFFFFF) & 0xFFFFFFFF
                    struct.pack_into('<I', hdr, 4, new_entry_crc)

                    data[eo:eo + 32] = hdr
                    data[data_off:data_off + max_data] = (
                        new_value_bytes + b'\xff' * (max_data - new_data_len)
                    )
                    for idx in range(run_start, run_start + entry_span):
                        set_entry_state(data, offset, idx, STATE_WRITTEN)

                    print(f"Inserted ota_url: '{new_url}' "
                          f"(len={new_data_len} bytes, span={entry_span}, "
                          f"slot={run_start}, page=0x{offset:x})")
                    modified = True
                    break
            offset += PAGE_SIZE

    if not modified:
        print("Error: could not update or insert 'ota_url' in 'wifi' namespace (no space in ACTIVE page)")
        return None

    return bytes(data)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    mode = sys.argv[1]
    if mode == "read":
        binpath = sys.argv[2]
        with open(binpath, 'rb') as f:
            data = f.read()
        dump_binary(data)
        return

    binpath = mode
    new_url = sys.argv[2]

    with open(binpath, 'rb') as f:
        data = f.read()

    result = modify_ota_url(data, new_url)
    if result is None:
        sys.exit(1)

    outpath = binpath + ".modified"
    with open(outpath, 'wb') as f:
        f.write(result)
    print(f"Written to {outpath}")


if __name__ == '__main__':
    main()
