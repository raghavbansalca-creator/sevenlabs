"""Stand-in for api.telegram.org on the local test site. Records every call the app makes."""
import json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = sys.argv[1]
lock = threading.Lock()
counter = {"n": 5000}
state = {}

class H(BaseHTTPRequestHandler):
	def log_message(self, *a): pass
	def _send(self, code, body, ctype="application/json"):
		data = body if isinstance(body, bytes) else json.dumps(body).encode()
		self.send_response(code); self.send_header("Content-Type", ctype)
		self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
	def do_GET(self):
		if "/file/bot" in self.path:
			name = self.path.rsplit("/", 1)[-1]
			if name.startswith("PHOTO"):
				import base64
				png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
				return self._send(200, png, "image/png")
			return self._send(200, ("FILE-CONTENT:" + name).encode() * 20, "application/octet-stream")
		self._send(404, {"ok": False})
	def do_POST(self):
		length = int(self.headers.get("Content-Length") or 0)
		raw = self.rfile.read(length) if length else b"{}"
		try: payload = json.loads(raw or b"{}")
		except Exception: payload = {}
		method = self.path.rsplit("/", 1)[-1]
		with lock:
			counter["n"] += 1
			mid = counter["n"]
			with open(LOG, "a") as fh:
				fh.write(json.dumps({"method": method, "payload": payload, "message_id": mid}) + "\n")
		if method == "sendMessage":
			return self._send(200, {"ok": True, "result": {"message_id": mid}})
		if method == "getFile":
			fid = payload.get("file_id") or "x"
			size = 30 * 1024 * 1024 if fid.startswith("BIG") else 260
			return self._send(200, {"ok": True, "result": {"file_id": fid, "file_path": f"docs/{fid}.bin", "file_size": size}})
		if method == "setWebhook":
			state["url"] = payload.get("url")
		if method == "deleteWebhook":
			state["url"] = ""
		if method == "getWebhookInfo":
			return self._send(200, {"ok": True, "result": {"url": state.get("url", ""), "pending_update_count": 0}})
		self._send(200, {"ok": True, "result": True})

ThreadingHTTPServer(("127.0.0.1", 8081), H).serve_forever()
