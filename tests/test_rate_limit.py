from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import SlidingWindowLimiter, generation_limiter
from app.main import app


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_limiter_allows_up_to_limit_then_reports_wait():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(2, 60.0, clock=clock)
    assert limiter.try_acquire() is None
    clock.now += 10
    assert limiter.try_acquire() is None
    clock.now += 5
    assert limiter.try_acquire() == pytest.approx(45.0)


def test_limiter_frees_slots_as_window_slides():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(1, 60.0, clock=clock)
    assert limiter.try_acquire() is None
    clock.now += 59.9
    assert limiter.try_acquire() is not None
    clock.now += 0.1
    assert limiter.try_acquire() is None


def test_rejected_attempts_do_not_extend_the_wait():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(1, 60.0, clock=clock)
    limiter.try_acquire()
    for _ in range(5):
        clock.now += 10
        limiter.try_acquire()
    clock.now += 10
    assert limiter.try_acquire() is None


def test_zero_limit_disables():
    limiter = SlidingWindowLimiter(0, 60.0)
    assert all(limiter.try_acquire() is None for _ in range(100))


def test_regenerate_route_returns_429_with_retry_after(monkeypatch):
    monkeypatch.setattr(generation_limiter, "limit", 1)
    client = TestClient(app)
    body = {"section_title": "Summary", "rfp_text": "Need a vendor", "instructions": "Shorter"}
    with patch("app.api.routes.generation.regenerate_section", return_value={"title": "Summary", "content": "x"}):
        assert client.post("/regenerate-section", json=body).status_code == 200
        response = client.post("/regenerate-section", json=body)
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert "Too many generation requests" in response.json()["detail"]


def test_non_generation_routes_are_not_limited(monkeypatch):
    monkeypatch.setattr(generation_limiter, "limit", 1)
    client = TestClient(app)
    for _ in range(3):
        assert client.get("/available-sections").status_code == 200
