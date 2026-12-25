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
                self.assertEqual(hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest(), record["sha"])

    def test_original_key_bindings_and_layer_rule(self):
        source = (ROOT / "config/eyelash_sofle.keymap").read_text()
        bindings = [" ".join(x.split()) for x in re.findall(r"(?:sensor-)?bindings\s*=\s*<[\s\S]*?>\s*;", source)]
        self.assertEqual(bindings, BASE["keymap_bindings"])
        self.assertEqual(re.findall(r'label\s*=\s*"([^"]+)"', source), BASE["layer_names"])
        self.assertIn(BASE["conditional_layers"], " ".join(source.split()))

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
