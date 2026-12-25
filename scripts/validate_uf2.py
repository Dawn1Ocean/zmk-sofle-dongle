"""Validate the four firmware artifact files; never flash or execute them.

This checks format, family, block sequence and flash ranges. It does not infer
runtime reset behavior or board role from image bytes; those need build config.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

NORMAL_IMAGES = {
    "eyelash_sofle_central_dongle_oled.uf2": "dongle",
    "eyelash_sofle_peripheral_left.uf2": "left",
    "eyelash_sofle_peripheral_right.uf2": "right",
}
RESET_IMAGES = {"eyelash_sofle_settings_reset.uf2": "settings_reset"}
EXPECTED_NAMES = set(NORMAL_IMAGES) | set(RESET_IMAGES)
APP_START, APP_END, FLASH_END = 0x26000, 0xEC000, 0x100000
FAMILY = 0xADA52840


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_image(data, name):
    require(name in EXPECTED_NAMES, f"Unrecognized firmware filename: {name}")
    require(bool(data) and len(data) % 512 == 0, f"Invalid UF2 length: {name}")
    count = len(data) // 512
    numbers, ranges = set(), []
    for offset in range(0, len(data), 512):
        block = data[offset:offset + 512]
        magic0, magic1, flags, address, size, number, total, family = struct.unpack_from("<8I", block)
        require((magic0, magic1) == (0x0A324655, 0x9E5D5157) and
                struct.unpack_from("<I", block, 508)[0] == 0x0AB16F30, f"Invalid UF2 magic: {name}")
        require(flags == 0x2000 and family == FAMILY, f"Unexpected UF2 flags or MCU family: {name}")
        require(0 < size <= 476 and size % 4 == 0 and address % 4 == 0, f"Invalid UF2 payload alignment: {name}")
        require(total == count and number < count and number not in numbers, f"Invalid UF2 block sequence: {name}")
        require(address + size <= FLASH_END, f"Payload outside nRF52840 flash: {name}")
        if name in NORMAL_IMAGES:
            require(APP_START <= address and address + size <= APP_END, f"Normal image leaves application partition: {name}")
        numbers.add(number)
        ranges.append((address, address + size))
    require(numbers == set(range(count)), f"Incomplete UF2 block sequence: {name}")
    ranges.sort()
    require(all(end <= following[0] for (_, end), following in zip(ranges, ranges[1:])),
            f"Overlapping UF2 flash blocks: {name}")
    if name in NORMAL_IMAGES:
        require(ranges[0][0] == APP_START, f"Normal image does not start at application partition: {name}")
    return {
        "file": name, "role": (NORMAL_IMAGES | RESET_IMAGES)[name],
        "group": "normal" if name in NORMAL_IMAGES else "settings_reset",
        "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "blocks": count,
        "family": hex(FAMILY), "flags": "0x2000",
        "flash_start": hex(ranges[0][0]), "flash_end_exclusive": hex(ranges[-1][1]),
        "normal_application_partition_checked": name in NORMAL_IMAGES,
    }


def validate_directory(directory):
    members = list(directory.iterdir())
    names = {entry.name for entry in members}
    require(names == EXPECTED_NAMES,
            f"Firmware artifact filenames differ: missing={sorted(EXPECTED_NAMES - names)}, unexpected={sorted(names - EXPECTED_NAMES)}")
    require(all(entry.is_file() and not entry.is_symlink() for entry in members), "Firmware artifact must contain four regular files")
    return [validate_image((directory / name).read_bytes(), name) for name in sorted(EXPECTED_NAMES)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Downloaded firmware artifact directory")
    parser.add_argument("--report", type=Path, help="Write JSON results, including on failure")
    args = parser.parse_args()
    report = {"status": "running", "scope": "UF2 format, family, sequence and normal application partitions; runtime behavior is not inferred", "files": []}
    try:
        report["files"] = validate_directory(args.directory)
        report["status"] = "passed"
    except (OSError, ValueError) as error:
        report["status"] = "failed"
        report["error"] = str(error)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
