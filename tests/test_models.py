"""Lenient optional numbers: one bad value never fails a whole page."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from iptv_core.models import AccountInfo, Episode, Movie, MovieInfo, Season, SeriesInfo


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("7.4", 7.4),
        (8, 8.0),
        (" 6 ", 6.0),
        ("N/A", None),
        ("", None),
        (None, None),
        ("nan", None),
        ("inf", None),
        (True, None),
        ([], None),
    ],
)
def test_optional_float(raw: object, expected: float | None) -> None:
    assert Movie.model_validate({"stream_id": 1, "name": "x", "rating": raw}).rating == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("6120", 6120), (6120, 6120), ("6120.9", 6120), (6120.5, 6120), ("45:00", None), ("", None)],
)
def test_optional_int(raw: object, expected: int | None) -> None:
    info = MovieInfo.model_validate({"info": {"duration_secs": raw}, "movie_data": {}})
    assert info.duration_secs == expected
    episode = Episode.model_validate({"id": 1, "info": {"duration_secs": raw}})
    assert episode.duration_secs == expected


def test_bad_metadata_does_not_fail_a_series() -> None:
    info = SeriesInfo.model_validate(
        {
            "info": {"rating": "N/A"},
            "seasons": [{"season_number": 1, "episode_count": "abc"}],
            "episodes": {"1": [{"id": "9", "info": {"duration_secs": "45:00"}}]},
        }
    )
    assert info.rating is None
    assert info.seasons[0].episode_count is None
    assert info.episodes_in(1)[0].duration_secs is None


def test_required_ids_stay_strict() -> None:
    with pytest.raises(ValidationError):
        Movie.model_validate({"stream_id": "N/A", "name": "x"})
    with pytest.raises(ValidationError):
        Season.model_validate({"season_number": "abc"})


def test_junk_account_numbers_become_unknown() -> None:
    info = AccountInfo.model_validate(
        {"user_info": {"auth": 1, "exp_date": "N/A", "max_connections": "abc", "active_cons": "0"}}
    )
    assert info.is_authenticated
    assert (info.user_info.exp_date, info.user_info.max_connections) == (None, None)
    assert info.user_info.active_cons == 0
