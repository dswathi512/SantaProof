"""In-memory repository implementations.

Isolated per instance — no global shared state. Suitable for tests and
local development without AWS credentials. DynamoDB-backed implementations
will satisfy the same interfaces later.
"""
