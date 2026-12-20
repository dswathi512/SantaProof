"""Local development API server — DEV ONLY, never deployed.

Serves the production ``bootstrap.build_handler`` wiring (real
DynamoDB tables, KMS envelope cipher, Cognito-claims auth) over plain
HTTP so the Vite frontend can be exercised end-to-end on localhost.

JWT handling — this is NOT an auth bypass:

- API Gateway's JWT authorizer normally verifies the Cognito token
  (signature, issuer, expiry, client) and injects verified claims into
  ``requestContext.authorizer.jwt.claims``. The application handler
  trusts that context by design (``auth/boundary.py``).
- This shim plays the authorizer's role locally: it verifies the
  ``Authorization: Bearer`` token against the user pool's real JWKS
  (RSA signature + ``exp`` + ``iss``), checks ``client_id`` and
  ``token_use == "access"``, then injects the verified claims into a
  synthetic API Gateway v2 event. Forged or expired tokens are
  rejected before the handler runs — identical guarantees to the
  deployed path.

Required environment (same names as the Lambda):

- ``AWS_REGION`` (or default credential chain region) — e.g.
  ``ap-southeast-2``
- AWS credentials with DynamoDB + KMS access to the dev stack
- ``KMS_KEY_ID`` — the deployed ``SantaProofKmsKey`` id/ARN (needed for
  assignment/proposal payload encryption)
- ``COGNITO_ISSUER`` — e.g.
  ``https://cognito-idp.ap-southeast-2.amazonaws.com/ap-southeast-2_XXXX``
- ``COGNITO_CLIENT_ID`` — the app client id
- ``SANTAPROOF_TABLE_PREFIX`` — e.g. ``santaproof-dev``
- ``CORS_ALLOWED_ORIGINS`` — e.g. ``http://localhost:5173``
- ``LOCAL_API_PORT`` — optional, default 8000

Run from ``backend/``::

    python -m scripts.local_api

Then point the frontend at it::

    # frontend/.env
    VITE_API_BASE_URL=http://localhost:8000
"""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# -- JWT verification (stdlib + cryptography, already a project dep) ---------


def _b64url_uint(value: str) -> int:
    pad = "=" * (-len(value) % 4)
    return int.from_bytes(base64.urlsafe_b64decode(value + pad), "big")


def _jwks_keys(issuer: str) -> dict[str, Any]:
    url = f"{issuer}/.well-known/jwks.json"
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read())["keys"]


def _verify_token(token: str, *, issuer: str, client_id: str) -> dict[str, Any]:
    """Verify a Cognito access token; return its claims or raise."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
    except ValueError:
        raise ValueError("malformed token") from None
    header = json.loads(_b64_decode(header_b64))
    claims = json.loads(_b64_decode(payload_b64))
    if header.get("alg") != "RS256":
        raise ValueError("unexpected token algorithm")

    kid = header.get("kid")
    jwk = next((k for k in _jwks_keys(issuer) if k.get("kid") == kid), None)
    if jwk is None:
        raise ValueError("unknown signing key")
    public_key = rsa.RSAPublicNumbers(
        _b64url_uint(jwk["e"]), _b64url_uint(jwk["n"])
    ).public_key()
    signature = _b64_decode(sig_b64)
    signing_input = f"{header_b64}.{payload_b64}".encode()
    try:
        public_key.verify(
            signature, signing_input, padding.PKCS1v15(), hashes.SHA256()
        )
    except InvalidSignature:
        raise ValueError("invalid token signature") from None

    import time

    if not claims.get("exp") or claims["exp"] < time.time():
        raise ValueError("token expired")
    if claims.get("iss") != issuer:
        raise ValueError("unexpected issuer")
    # Cognito access tokens carry client_id (not aud).
    if claims.get("client_id") != client_id:
        raise ValueError("unexpected client")
    if claims.get("token_use") != "access":
        raise ValueError("not an access token")
    if not claims.get("sub"):
        raise ValueError("missing subject")
    return claims


def _b64_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


# -- HTTP -> API Gateway v2 event --------------------------------------------


def _v2_event(
    method: str,
    path: str,
    headers: dict[str, str],
    body: str | None,
    claims: dict[str, Any] | None,
) -> dict[str, Any]:
    query = ""
    if "?" in path:
        path, query = path.split("?", 1)
    lower_headers = {k.lower(): v for k, v in headers.items()}
    params: dict[str, str] = {}
    for pair in query.split("&"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            params[k] = v
    request_context: dict[str, Any] = {
        "accountId": "local",
        "apiId": "local",
        "domainName": "localhost",
        "requestId": "local-request",
        "routeKey": "$default",
        "stage": "$default",
        "time": "01/Jan/2026:00:00:00 +0000",
        "timeEpoch": 0,
        "http": {
            "method": method,
            "path": path,
            "protocol": "HTTP/1.1",
            "sourceIp": "127.0.0.1",
            "userAgent": "local-api-shim",
        },
    }
    if claims is not None:
        request_context["authorizer"] = {"jwt": {"claims": claims}}
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": query,
        "cookies": [],
        "headers": lower_headers,
        "queryStringParameters": params or None,
        "requestContext": request_context,
        "body": body,
        "isBase64Encoded": False,
    }


# -- server -------------------------------------------------------------------


def main() -> int:
    required = [
        "KMS_KEY_ID",
        "COGNITO_ISSUER",
        "COGNITO_CLIENT_ID",
        "SANTAPROOF_TABLE_PREFIX",
        "CORS_ALLOWED_ORIGINS",
    ]
    missing = [n for n in required if not os.environ.get(n)]
    if missing:
        print(
            "local_api: missing required env vars: " + ", ".join(missing),
            file=sys.stderr,
        )
        return 2

    # Deferred import: boto3 stays out of the import path until the
    # server actually starts (same pattern as bootstrap/lambda_entry).
    from bootstrap import build_handler

    issuer = os.environ["COGNITO_ISSUER"]
    client_id = os.environ["COGNITO_CLIENT_ID"]
    port = int(os.environ.get("LOCAL_API_PORT", "8000"))
    handler = build_handler()

    class LocalApiHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _dispatch(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode("utf-8") if length else None
            path = self.path

            claims = None
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                try:
                    claims = _verify_token(
                        auth[7:].strip(), issuer=issuer, client_id=client_id
                    )
                except Exception:
                    self._send_json(
                        401, {"error": "unauthenticated"}, origin=self._origin()
                    )
                    return
            elif method != "OPTIONS" and path != "/health":
                # No token: still build the event — the handler's own
                # auth boundary returns the correct 401/403 itself.
                pass

            event = _v2_event(
                method,
                path,
                dict(self.headers.items()),
                body,
                claims,
            )
            try:
                result = handler(event, None)
            except Exception:
                self._send_json(500, {"error": "internal_error"})
                return
            status = int(result.get("statusCode", 500))
            resp_headers = {
                k: v for k, v in (result.get("headers") or {}).items()
            }
            payload = result.get("body") or ""
            self.send_response(status)
            for k, v in resp_headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(payload.encode())))
            self.end_headers()
            if payload:
                self.wfile.write(payload.encode())

        def _origin(self) -> str | None:
            return self.headers.get("Origin")

        def _send_json(self, status: int, payload: dict, origin: str | None = None):
            body = json.dumps(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

        do_GET = lambda self: self._dispatch("GET")  # noqa: E731
        do_POST = lambda self: self._dispatch("POST")  # noqa: E731
        do_PUT = lambda self: self._dispatch("PUT")  # noqa: E731
        do_PATCH = lambda self: self._dispatch("PATCH")  # noqa: E731
        do_DELETE = lambda self: self._dispatch("DELETE")  # noqa: E731
        do_OPTIONS = lambda self: self._dispatch("OPTIONS")  # noqa: E731

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write("local_api " + (fmt % args) + "\n")

    print(
        f"SantaProof local API on http://localhost:{port} "
        f"(tables: {os.environ['SANTAPROOF_TABLE_PREFIX']}*)"
    )
    ThreadingHTTPServer(("127.0.0.1", port), LocalApiHandler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
