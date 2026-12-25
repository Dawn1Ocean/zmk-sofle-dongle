"""Guard the user's existing Sofle hardware and bindings during migration."""
import hashlib
import json
from pathlib import Path
import re
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "scripts/sofle-hardware-baseline.json").read_text())

class SofleBaseline(unittest.TestCase):
    def test_hardware_and_layout_bytes(self):
        for record in BASE["hardware"]:
            with self.subTest(path=record["path"]):
                raw = (ROOT / record["path"]).read_bytes()
                for change in BASE.get("approved_compatibility_replacements", []):
                    if change["path"] == record["path"]:
                        self.assertEqual(raw.count(change["new"].encode()), 1)
                        self.assertNotIn(change["old"].encode(), raw)
                        raw = raw.replace(change["new"].encode(), change["old"].encode(), 1)
                self.assertEqual(hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest(), record["sha"])

    def test_original_key_bindings_and_layer_rule(self):
        source = (ROOT / "config/eyelash_sofle.keymap").read_text()
        bindings = [" ".join(x.split()) for x in re.findall(r"(?:sensor-)?bindings\s*=\s*<[\s\S]*?>\s*;", source)]
        self.assertEqual(bindings, BASE["keymap_bindings"])
        self.assertEqual(re.findall(r'label\s*=\s*"([^"]+)"', source), BASE["layer_names"])
        self.assertIn(BASE["conditional_layers"], " ".join(source.split()))

    def test_sleep_and_encoder_are_device_specific(self):
        common = (ROOT / "config/eyelash_sofle.conf").read_text()
        self.assertNotRegex(common, r"(?m)^CONFIG_ZMK_SLEEP=")
        self.assertNotRegex(common, r"(?m)^CONFIG_EC11=")
        self.assertNotRegex(common, r"(?m)^CONFIG_ZMK_IDLE_SLEEP_TIMEOUT=")
        self.assertNotRegex(common, r"(?m)^CONFIG_ZMK_KSCAN_DEBOUNCE_")
        shields = ROOT / "boards/shields/eyelash_sofle"
        for side in ("central_dongle", "peripheral_left", "peripheral_right"):
            conf = (shields / ("eyelash_sofle_" + side + ".conf")).read_text()
            self.assertNotIn("CONFIG_WS2812_STRIP=y", conf)
            self.assertIn("CONFIG_ZMK_SLEEP=" + ("n" if side == "central_dongle" else "y"), conf)
            self.assertEqual("CONFIG_EC11=y" in conf, side == "peripheral_left")
            self.assertIn("CONFIG_ZMK_BACKLIGHT_AUTO_OFF_IDLE=y", conf)
            if side != "central_dongle":
                self.assertIn("CONFIG_ZMK_USB=n", conf)
                self.assertIn("CONFIG_ZMK_IDLE_SLEEP_TIMEOUT=7200000", conf)
                self.assertIn("CONFIG_ZMK_KSCAN_DEBOUNCE_PRESS_MS=3", conf)
                self.assertIn("CONFIG_ZMK_KSCAN_DEBOUNCE_RELEASE_MS=5", conf)

    def test_matrix_no_nosd_or_cornix(self):
        matrix = yaml.safe_load((ROOT / "build.yaml").read_text())["include"]
        self.assertEqual(len(matrix), 4)
        self.assertTrue(all(x["board"] == "nice_nano@2.0.0//zmk" for x in matrix))
        self.assertTrue(all("nosd" not in str(x) and "cornix" not in str(x) for x in matrix))
        self.assertEqual([x["shield"] for x in matrix],
            ["eyelash_sofle_central_dongle dongle_display", "eyelash_sofle_peripheral_left nice_view",
             "eyelash_sofle_peripheral_right nice_view", "settings_reset"])

if __name__ == "__main__":
    unittest.main()
