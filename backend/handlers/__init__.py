"""HTTP/Lambda handlers.

Entry points (deployment targets for Phase 9 SAM):

- ``api_handler`` / ``lambda_entry.handler`` — the application API
  Lambda (API Gateway HTTP API -> services -> DynamoDB/KMS).
- ``health_lambda_handler`` / ``health.lambda_handler`` — the
  standalone health-check Lambda only.

The two are deliberately distinct names: configuring the API Lambda
with the health handler would silently serve liveness responses for
every route.
"""

from . import lambda_entry
from .api import ServiceRegistry, create_handler
from .health import health_check
from .health import lambda_handler as health_lambda_handler
from .lambda_entry import handler as api_handler

__all__ = [
    "ServiceRegistry",
    "api_handler",
    "create_handler",
    "health_check",
    "health_lambda_handler",
    "lambda_entry",
]
