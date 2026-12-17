"""Single-purpose MESSAGE input worker with a line-delimited JSON protocol."""

import json
from pathlib import Path
import sys

from src.native_message_input import NativeMessageInputDirect
from src.window_geometry import physical_coordinates


def main(argv):
    if len(argv) != 1:
        return 2
    bridge = NativeMessageInputDirect(Path(argv[0]))
    for line in sys.stdin:
        try:
            request = json.loads(line)
            # Parent sends physical client pixels. This separate process has
            # its own DPI context; inheriting the parent's context is impossible.
            with physical_coordinates():
                operation=request.get('operation','click')
                if operation=='drag':
                    bridge.drag(int(request['hwnd']),tuple(map(int,request['start'])),tuple(map(int,request['end'])))
                elif operation=='move':
                    bridge.move(int(request['hwnd']),tuple(map(int,request['point'])))
                elif operation=='click':
                    if request['button'] not in ('left','right'):raise ValueError('invalid_button')
                    bridge.click(int(request["hwnd"]),tuple(map(int, request["point"])),str(request["button"]))
                else:raise ValueError('unsupported_input_operation')
            response = {"ok": True}
        except Exception as exc:
            response = {"ok": False,
                        "error": f"{type(exc).__name__}:{exc}"}
        print(json.dumps(response, ensure_ascii=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
