import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TARGETS = {
    "n8n": "http://n8n:5678/healthz/readiness",
    "ollama": "http://ollama:11434/api/tags",
    "mcp-tickets": "http://mcp-tickets:8000/health",
    "mcp-knowledge": "http://mcp-knowledge:8000/health",
}

def probe(item):
    name, url = item
    started = time.monotonic()
    success = 0
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=3) as response:
            success = int(response.status == 200)
    except Exception:
        pass
    return name, success, time.monotonic() - started

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return

        lines = [
            "# HELP support_component_up Component HTTP health: 1=up, 0=down.",
            "# TYPE support_component_up gauge",
            "# HELP support_probe_duration_seconds Health check duration.",
            "# TYPE support_probe_duration_seconds gauge",
        ]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for name, success, duration in pool.map(probe, TARGETS.items()):
                lines.append(f'support_component_up{{component="{name}"}} {success}')
                lines.append(
                    f'support_probe_duration_seconds{{component="{name}"}} {duration:.6f}'
                )

        body = ("\n".join(lines) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

print("Support exporter listening on :9108", flush=True)
ThreadingHTTPServer(("0.0.0.0", 9108), Handler).serve_forever()
