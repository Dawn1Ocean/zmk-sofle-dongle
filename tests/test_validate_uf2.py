"""Small positive/negative corpus for the CI artifact gate; no hardware writes."""

import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("validate_uf2", ROOT / "scripts/validate_uf2.py")
uf2 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uf2)
NORMAL = "eyelash_sofle_peripheral_right.uf2"


def block(number, total, address):
    data = bytearray(512)
    struct.pack_into("<8I", data, 0, 0x0A324655, 0x9E5D5157, 0x2000,
                     address, 256, number, total, 0xADA52840)
    struct.pack_into("<I", data, 508, 0x0AB16F30)
    return bytes(data)


def word(data, index, value):
    result = bytearray(data)
    struct.pack_into("<I", result, index * 4, value)
    return bytes(result)


class Uf2Tests(unittest.TestCase):
    def setUp(self):
        self.valid = block(0, 2, 0x26000) + block(1, 2, 0x26100)

    def test_valid_complete_blocks_may_arrive_out_of_order(self):
        result = uf2.validate_image(self.valid[512:] + self.valid[:512], NORMAL)
        self.assertEqual(result["blocks"], 2)
        self.assertEqual(result["flash_start"], "0x26000")
        self.assertEqual(result["flash_end_exclusive"], "0x26200")
        self.assertTrue(result["normal_application_partition_checked"])

    def test_reject_bad_format_family_or_nonflash_flags(self):
        variants = {
            "truncated": self.valid[:-1],
            "magic": word(self.valid, 0, 0),
            "trailer": word(self.valid, 127, 0),
            "family": word(self.valid, 7, 0),
            "nonflash_flag": word(self.valid, 2, 0x2001),
            "empty_payload": word(self.valid, 4, 0),
        }
        for case, data in variants.items():
            with self.subTest(case=case), self.assertRaises(ValueError):
                uf2.validate_image(data, NORMAL)

    def test_reject_missing_duplicate_or_out_of_range_block_number(self):
        variants = (self.valid[:512], self.valid[:512] * 2, word(self.valid, 5, 2))
        for data in variants:
            with self.subTest(data=data[:32]), self.assertRaises(ValueError):
                uf2.validate_image(data, NORMAL)

    def test_reject_normal_image_outside_application_or_overlapping(self):
        for address in (0, 0x26080, 0xEC000, 0x100000):
            with self.subTest(address=hex(address)), self.assertRaises(ValueError):
                uf2.validate_image(block(0, 2, 0x26000) + block(1, 2, address), NORMAL)
        # A last block ending exactly at the settings boundary is still in-range.
        uf2.validate_image(block(0, 2, 0x26000) + block(1, 2, 0xEBF00), NORMAL)

    def test_exact_names_keep_normal_and_reset_outputs_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for name in uf2.EXPECTED_NAMES:
                (directory / name).write_bytes(self.valid)
            files = uf2.validate_directory(directory)
            self.assertEqual(sum(f["group"] == "normal" for f in files), 3)
            self.assertEqual(sum(f["group"] == "settings_reset" for f in files), 1)
            (directory / NORMAL).rename(directory / "right.uf2")
            with self.assertRaises(ValueError):
                uf2.validate_directory(directory)
            (directory / "right.uf2").rename(directory / NORMAL)
            (directory / "README.txt").write_text("Not part of the firmware artifact")
            with self.assertRaises(ValueError):
                uf2.validate_directory(directory)


if __name__ == "__main__":
    unittest.main(verbosity=2)
