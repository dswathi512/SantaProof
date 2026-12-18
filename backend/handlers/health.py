"""Health-check handler.

Returns a simple liveness response. No AWS dependencies so it can run
locally and in tests.
"""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer


def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "santaproof-backend"}


def lambda_handler(event: dict, context: object) -> dict:
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(health_check()),
    }


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if self.path != "/health":
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps(health_check()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    port = 8000
    print(f"SantaProof backend health endpoint on http://localhost:{port}/health")
    HTTPServer(("127.0.0.1", port), _HealthHandler).serve_forever()
