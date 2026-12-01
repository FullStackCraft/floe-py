import pytest

from floe.apiclient import _parse_dealer_minute_surface


def test_parse_dealer_minute_surface_accepts_production_wire_shape():
    row = _parse_dealer_minute_surface(
        {
            "session_minute": 0,
            "spot": 512.25,
            "vix": 19.3,
            "surfaces_jsonb": {
                "gamma": [
                    {
                        "strike": 510,
                        "call": 1_200_000,
                        "put": -900_000,
                        "net": 300_000,
                    }
                ],
                "vanna": [],
                "charm": [],
                "iv": [{"strike": 510, "call": 0.24, "put": 0.26, "net": 0.25}],
            },
            "metadata_jsonb": {"source": "calc-engine"},
        }
    )

    assert len(row.surfaces.gamma) == 1
    assert row.surfaces.gamma[0].call == 1_200_000
    assert row.surfaces.gamma[0].put == -900_000
    assert row.surfaces.gamma[0].net == 300_000
    assert row.surfaces.iv[0].net == 0.25
    assert row.metadata["source"] == "calc-engine"


def test_parse_dealer_minute_surface_keeps_legacy_surface_shape():
    row = _parse_dealer_minute_surface(
        {
            "surfaces": {
                "gamma": [{"strike": 510, "value": 123}],
                "vanna": [],
                "charm": [],
                "iv": [],
            }
        }
    )

    assert row.surfaces.gamma[0].value == 123


def test_parse_dealer_minute_surface_rejects_missing_surface_payload():
    with pytest.raises(ValueError, match="missing surfaces/surfaces_jsonb"):
        _parse_dealer_minute_surface({"session_minute": 0})
