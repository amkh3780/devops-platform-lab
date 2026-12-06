"""Tiny synthetic release endpoint; standard library only, no external services."""
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

RELEASE = {'version': Path(__file__).with_name('version').read_text().strip()}
assert set(RELEASE) == {'version'} and RELEASE['version'] in {'v1', 'v2'}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, _format, *args):
        # No client addresses, URLs, headers or query strings in runtime logs.
        pass

    def do_GET(self):
        route = urlsplit(self.path).path
        if route == '/version':
            data = json.dumps(RELEASE).encode()
            content_type = 'application/json'
        elif route in {'/healthz', '/readyz'}:
            data = b'{"status":"ok"}'
            content_type = 'application/json'
        elif route == '/':
            version = html.escape(RELEASE['version'])
            data = ('''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Version Demo | GitOps Lab</title><style>
body{margin:0;background:#101b2c;color:#e8eef8;font:18px system-ui,sans-serif;display:grid;min-height:100vh;place-items:center}
main{max-width:680px;margin:32px;padding:48px;border:1px solid #35465e;border-radius:20px;background:#17283f}
small{color:#8edbc9;letter-spacing:.15em}h1{font-size:64px;margin:20px 0}p{line-height:1.6;color:#bfd0e4}code{color:#8edbc9}
</style><main><small>DEVOPS PLATFORM LAB</small><h1>''' + version + '''</h1>
<p>Actual synthetic workload served by Python in Kubernetes. Argo CD reconciles this release from the public Git repository.</p>
<p><code>GET /version</code> returns the declared release. This small functional demonstration does not measure production capacity or availability.</p></main></html>''').encode()
            content_type = 'text/html; charset=utf-8'
        else:
            data = b'{"error":"not_found"}'
            content_type = 'application/json'
        self.send_response(404 if route not in {'/', '/version', '/healthz', '/readyz'} else 200)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 8080), Handler).serve_forever()
