from datetime import datetime
from unittest.mock import Mock

import pytest
import requests

import clock


@pytest.mark.parametrize(
    "hour, expected_24h, expected_12h",
    [
        (0, "00:05:09", "12:05:09 AM"),
        (12, "12:05:09", "12:05:09 PM"),
        (15, "15:05:09", "03:05:09 PM"),
    ],
)
def test_format_time(hour, expected_24h, expected_12h):
    moment = datetime(2025, 1, 1, hour, 5, 9)
    assert clock.format_time(moment, True) == expected_24h
    assert clock.format_time(moment, False) == expected_12h


def test_city_name():
    assert clock.city_name("America/New_York") == "New York"


def test_settings_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    settings = {"use_24h": False, "theme": "light", "cities": ["Asia/Kolkata"]}
    assert clock.save_settings(settings, path)
    assert clock.load_settings(path) == settings


@pytest.mark.parametrize(
    "content",
    [None, "{not json", "[]", '{"use_24h": "yes", "theme": ["x"], "cities": 5}'],
)
def test_bad_settings_use_defaults(tmp_path, content):
    path = tmp_path / "settings.json"
    if content is not None:
        path.write_text(content)
    assert clock.load_settings(path) == {
        "use_24h": True,
        "theme": "dark",
        "cities": clock.DEFAULT_CITIES,
    }


def test_invalid_and_duplicate_cities_are_dropped(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"cities": ["Asia/Tokyo", "Nowhere/Land", 3, "Asia/Tokyo"]}')
    assert clock.load_settings(path)["cities"] == ["Asia/Tokyo"]


def test_save_failure_is_reported(tmp_path):
    assert clock.save_settings({}, tmp_path / "missing" / "settings.json") is False


def fake_response(monkeypatch, payload):
    monkeypatch.setattr(
        clock.requests, "get", Mock(return_value=Mock(json=Mock(return_value=payload)))
    )


def test_location_and_temperature(monkeypatch):
    fake_response(monkeypatch, {"city": "Mysuru", "loc": "12.30,76.65"})
    assert clock.get_location() == ("Mysuru", 12.30, 76.65)
    fake_response(monkeypatch, {"current": {"temperature_2m": 0}})
    assert clock.fetch_temperature(12.30, 76.65) == 0.0


@pytest.mark.parametrize("payload", [{}, [], {"loc": "bad"}, {"current": None}])
def test_unexpected_responses_return_none(monkeypatch, payload):
    fake_response(monkeypatch, payload)
    assert clock.get_location() is None
    assert clock.fetch_temperature(1, 2) is None


def test_network_failure_returns_none(monkeypatch):
    monkeypatch.setattr(clock.requests, "get", Mock(side_effect=requests.ConnectionError))
    assert clock.get_location() is None
    assert clock.fetch_temperature(1, 2) is None
