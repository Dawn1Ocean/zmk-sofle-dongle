"""Narrow, context-checked fixes for pinned RPC dependencies."""
from pathlib import Path
import sys
app = Path(sys.argv[1])
def fix(path, changes):
    s = path.read_text()
    for old, new in changes:
        if s.count(new) == 1:
            continue
        if s.count(old) != 1:
            sys.exit(f"Unexpected patch context in {path}")
        s = s.replace(old, new, 1)
    path.write_text(s)
    print(f"RPC warning patch verified: {path.name}")
fix(app / "include/zmk/event_manager.h", [
    ("#include <zmk/split/transport/types.h>", "#include <zmk/split/transport/types.h>\n#if IS_ENABLED(CONFIG_ZMK_SPLIT_ROLE_CENTRAL)\nint zmk_split_central_send_relay_event(struct zmk_split_relay_event_payload *payload);\n#endif"),
])
fix(app / "include/zmk/studio/custom.h", [
    ("#include <proto/zmk/custom.pb.h>", "#include <stdint.h>\n#include <proto/zmk/custom.pb.h>"),
    ("static void *zmk_rpc_custom_subsystem_response_buffer_seq_", "static uintptr_t zmk_rpc_custom_subsystem_response_buffer_seq_"),
    ("const void *seq = (void *)*arg;", "const uintptr_t seq = (uintptr_t)*arg;"),
    ("++zmk_rpc_custom_subsystem_response_buffer_seq_", "(void *)(uintptr_t)++zmk_rpc_custom_subsystem_response_buffer_seq_"),
])
fix(app.parent.parent / "zmk-module-settings-rpc/src/studio/settings_rpc_handler.c", [
    ('LOG_ERR("Failed to get subsystem index");\n        return -ENOENT;', 'LOG_ERR("Failed to get subsystem index");\n        return;'),
])
