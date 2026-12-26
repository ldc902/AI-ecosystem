"""Tests for bounded per-scene trimming in the isolated film worker."""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

from app.media_editing import normalize_scene_ranges


WORKER_PATH = Path(__file__).resolve().parents[2] / "media" / "execute.py"
WORKER = runpy.run_path(str(WORKER_PATH), run_name="media_execute")
_validate_job = WORKER["_validate_job"]
_clip_range = WORKER["_clip_range"]
_scene_video_filter = WORKER["_scene_video_filter"]


def _job(scene_ranges):
    return {
        "id": "e58fbf8a-49af-4f87-9055-ec59632f94fb",
        "action": "assemble_film",
        "scene_count": 2,
        "scene_ranges": scene_ranges,
        "soundtrack_extension": None,
        "resolution": "1080p",
        "fps": 24,
        "timeout_seconds": 240,
    }


def test_scene_ranges_default_to_full_source_clips():
    assert normalize_scene_ranges(None, 2) == [None, None]
    assert normalize_scene_ranges([None, {}], 2) == [None, None]


def test_scene_ranges_preserve_explicit_per_scene_in_and_out_points():
    result = normalize_scene_ranges(
        [{"start_seconds": 1.25, "end_seconds": 4.5}, {"start_seconds": 2}],
        2,
    )
    assert result == [
        {"start_seconds": 1.25, "end_seconds": 4.5},
        {"start_seconds": 2.0, "end_seconds": None},
    ]


@pytest.mark.parametrize("ranges", [
    [{"start_seconds": float("inf")}, None],
    [{"start_seconds": -1}, None],
    [{"start_seconds": True}, None],
    [{"start_seconds": 4, "end_seconds": 4}, None],
    [{"start_seconds": 1, "end_seconds": float("nan")}, None],
    [{"start_seconds": 1, "unexpected": 2}, None],
])
def test_scene_ranges_reject_malformed_or_unsafe_values(ranges):
    with pytest.raises(ValueError):
        normalize_scene_ranges(ranges, 2)


def test_worker_requires_and_validates_exact_range_count():
    validated = _validate_job(_job([{"start_seconds": 1, "end_seconds": 3}, None]))
    assert validated["scene_ranges"] == [
        {"start_seconds": 1.0, "end_seconds": 3.0},
        None,
    ]
    with pytest.raises(ValueError, match="exactly one entry"):
        _validate_job(_job([None]))


def test_worker_rejects_ranges_outside_source_duration_and_builds_trim_filter():
    selected = _clip_range({"start_seconds": 1.5, "end_seconds": 4.0}, 5.0)
    assert selected == (1.5, 4.0)
    assert _clip_range({"start_seconds": 2.0, "end_seconds": None}, 5.0) == (2.0, 5.0)
    with pytest.raises(ValueError, match="beyond the duration"):
        _clip_range({"start_seconds": 1.0, "end_seconds": 5.2}, 5.0)
    with pytest.raises(ValueError, match="at or after"):
        _clip_range({"start_seconds": 5.0, "end_seconds": None}, 5.0)
    built = _scene_video_filter(1, selected, fps=24, width=1920, height=1080)
    assert built.startswith("[1:v:0]trim=start=1.500000:end=4.000000,fps=24,")
