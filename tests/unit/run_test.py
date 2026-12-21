"""Tests for the app.run module."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.auth import refresh_tokens
from app.db.database import get_db
from app.run import app
from app.services import rate_limit


def test_health_endpoint_no_db_query():
    """
    Asserts the app can serve /health when the database is unreachable
    and stamps baseline security headers on responses.
    """
    with patch('app.db.database.SessionLocal', side_effect=Exception('DB is down')):
        with patch('app.run.get_db', side_effect=Exception('DB is down')):
            client = TestClient(app)
            response = client.get('/health')
            assert response.status_code == 200
            data = response.json()
            assert data['status'] == 'ok'
            assert 'env' in data
            assert 'git_sha' in data
            assert response.headers['strict-transport-security'] == (
                'max-age=31536000; includeSubDomains'
            )
            assert response.headers['x-content-type-options'] == 'nosniff'
            assert response.headers['x-frame-options'] == 'DENY'
            assert response.headers['referrer-policy'] == (
                'strict-origin-when-cross-origin'
            )


def test_refresh_and_logout_rate_limited(monkeypatch):
    """Unauthenticated guessing on /refresh and /logout hits auth_rate_limit."""
    rate_limit.reset()
    fake_settings = SimpleNamespace(
        rate_limits_enabled=True,
        env='prod',
        rate_limit_auth=2,
        rate_limit_refresh=60,
    )
    monkeypatch.setattr(rate_limit, 'get_settings', lambda: fake_settings)

    def _fake_db():
        return MagicMock()

    app.dependency_overrides[get_db] = _fake_db
    try:
        with (
            patch('app.auth.refresh_tokens.peek_user', return_value=None),
            patch(
                'app.auth.refresh_tokens.rotate_refresh_token',
                side_effect=refresh_tokens.RefreshTokenError('bad'),
            ),
            patch('app.auth.refresh_tokens.revoke_refresh_token', return_value=None),
        ):
            client = TestClient(app)
            assert (
                client.post(
                    '/v1/auth/refresh', json={'refresh_token': 'bad'}
                ).status_code
                == 401
            )
            assert (
                client.post(
                    '/v1/auth/refresh', json={'refresh_token': 'bad'}
                ).status_code
                == 401
            )
            assert (
                client.post(
                    '/v1/auth/refresh', json={'refresh_token': 'bad'}
                ).status_code
                == 429
            )

            rate_limit.reset()
            assert (
                client.post(
                    '/v1/auth/logout', json={'refresh_token': 'bad'}
                ).status_code
                == 204
            )
            assert (
                client.post(
                    '/v1/auth/logout', json={'refresh_token': 'bad'}
                ).status_code
                == 204
            )
            assert (
                client.post(
                    '/v1/auth/logout', json={'refresh_token': 'bad'}
                ).status_code
                == 429
            )
    finally:
        app.dependency_overrides.pop(get_db, None)
        rate_limit.reset()
