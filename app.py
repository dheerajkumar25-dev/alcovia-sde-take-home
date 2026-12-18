"""HTTP layer only. Run with: python3 app.py"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import tools

lock = threading.Lock()  # one request at a time, so two moves cannot both pass the checks


class Handler(BaseHTTPRequestHandler):
    def send(self, body, status=200):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def fail(self, code, message, status=200):
        self.send({"ok": False, "error": {"code": code, "message": message}}, status)

    def do_GET(self):
        if self.path != "/tools":
            return self.fail("not_found", "Unknown path.", 404)
        self.send({"tools": [
            {"name": name, "description": t["description"], "args_schema": t["args_schema"]}
            for name, t in tools.TOOLS.items()]})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= 100_000:
                return self.fail("invalid_request", "Request is too large.")
            raw = self.rfile.read(length)
            with lock:
                if self.path == "/reset":
                    tools.reset()
                    return self.send({"ok": True, "data": {}})
                if not self.path.startswith("/tools/"):
                    return self.fail("not_found", "Unknown path.", 404)
                data = tools.call(self.path[len("/tools/"):], json.loads(raw))
            self.send({"ok": True, "data": data})
        except tools.ToolError as e:
            self.fail(e.code, str(e))
        except ValueError:
            self.fail("invalid_request", "Body is not valid JSON.")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Listening on http://localhost:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
