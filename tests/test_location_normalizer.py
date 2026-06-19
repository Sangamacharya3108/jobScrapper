"""Tests for location normalization."""

from src.services.location_normalizer import LocationNormalizer


def test_us_city_state():
    n = LocationNormalizer()
    r = n.normalize("San Francisco, CA")
    assert r.country == "USA"
    assert r.state == "California"
    assert r.city == "San Francisco"


def test_ny_not_country():
    n = LocationNormalizer()
    r = n.normalize("New York, NY")
    assert r.country == "USA"
    assert r.state == "New York"


def test_india_city():
    n = LocationNormalizer()
    r = n.normalize("Bangalore, Karnataka, India")
    assert r.country == "India"
    assert r.city == "Bangalore"


def test_remote_india():
    n = LocationNormalizer()
    r = n.normalize("Remote", "Work from home in India")
    assert r.is_remote
    assert r.country == "India" or "India" in r.normalized
