from handlers.health import health_check, lambda_handler


def test_health_check_payload():
    assert health_check() == {
        "status": "ok",
        "service": "santaproof-backend",
    }


def test_lambda_handler_response():
    response = lambda_handler({}, None)
    assert response["statusCode"] == 200
    assert "application/json" in response["headers"]["Content-Type"]
    assert '"status": "ok"' in response["body"]
