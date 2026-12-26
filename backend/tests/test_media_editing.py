"""Tests for bounded per-scene trimming in the isolated film worker."""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

from app.media_editing import (
    build_srt_document,
    is_media_assembly_task,
    normalize_scene_ranges,
    normalize_subtitle_cues,
)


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
        "subtitle_count": 0,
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


def test_worker_accepts_single_clip_edit_and_rejects_empty_media_jobs():
    one_clip = _job([None, None])
    one_clip["scene_count"] = 1
    one_clip["scene_ranges"] = [None]
    validated = _validate_job(one_clip)
    assert validated["scene_count"] == 1
    assert validated["scene_ranges"] == [None]
    empty = dict(one_clip, scene_count=0, scene_ranges=[])
    with pytest.raises(ValueError, match="1 to 12"):
        _validate_job(empty)


def test_single_clip_edit_has_a_trimmed_source_audio_filter():
    audio_filter = WORKER["_source_audio_filter"]((1.25, 4.5))
    assert audio_filter == (
        "[0:a:0]atrim=start=1.250000:end=4.500000,"
        "aresample=48000,asetpts=PTS-STARTPTS[aout]"
    )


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



def test_subtitle_cues_render_to_safe_srt_on_the_final_timeline():
    cues = normalize_subtitle_cues([
        {
            "start_seconds": 0.2,
            "end_seconds": 1.4,
            "text": "<b>{unsafe}</b>\\N Hello   world",
        }
    ])
    assert cues == [{
        "start_seconds": 0.2,
        "end_seconds": 1.4,
        "text": "‹b›(unsafe)‹/b›／N Hello world",
    }]
    document = build_srt_document(cues)
    assert document == (
        "1\n"
        "00:00:00,200 --> 00:00:01,400\n"
        "‹b›(unsafe)‹/b›／N Hello world\n"
    )
    WORKER["_validate_srt_document"](
        document,
        expected_count=1,
        film_duration=2.0,
    )


def test_subtitle_cues_reject_unordered_out_of_range_and_oversized_values():
    with pytest.raises(ValueError, match="ordered"):
        normalize_subtitle_cues([
            {"start_seconds": 2, "end_seconds": 3, "text": "Later"},
            {"start_seconds": 1, "end_seconds": 2, "text": "Earlier"},
        ])
    with pytest.raises(ValueError, match="positive time range"):
        normalize_subtitle_cues([
            {"start_seconds": 2, "end_seconds": 2, "text": "Empty"},
        ])
    with pytest.raises(ValueError, match="millisecond precision"):
        normalize_subtitle_cues([
            {"start_seconds": 0.0001, "end_seconds": 0.0002, "text": "Too short"},
        ])
    with pytest.raises(ValueError, match="characters"):
        normalize_subtitle_cues([
            {"start_seconds": 0, "end_seconds": 1, "text": "x" * 501},
        ])
    with pytest.raises(ValueError, match="no more than"):
        normalize_subtitle_cues([
            {"start_seconds": 0, "end_seconds": 1, "text": "x"}
            for _ in range(201)
        ])


def test_worker_validates_subtitle_count_and_final_film_duration():
    legacy_job = _job([None, None])
    legacy_job.pop("subtitle_count")
    assert _validate_job(legacy_job)["subtitle_count"] == 0
    job = _job([None, None])
    job["subtitle_count"] = 1
    assert _validate_job(job)["subtitle_count"] == 1
    bad_count = dict(job, subtitle_count=201)
    with pytest.raises(ValueError, match="between 0 and 200"):
        _validate_job(bad_count)
    document = build_srt_document(normalize_subtitle_cues([
        {"start_seconds": 1, "end_seconds": 2, "text": "A caption"},
    ]))
    with pytest.raises(ValueError, match="out of order, out of range"):
        WORKER["_validate_srt_document"](
            document,
            expected_count=1,
            film_duration=1.5,
        )


def test_worker_builds_a_fixed_local_subtitle_filter_path():
    job_id = "e58fbf8a-49af-4f87-9055-ec59632f94fb"
    value = WORKER["_subtitle_filter"](job_id)
    assert value == (
        f"subtitles=filename=/jobs/assets/{job_id}/captions.srt:"
        "fontsdir=/usr/share/fonts/truetype/dejavu:charenc=UTF-8"
    )
    with pytest.raises(ValueError):
        WORKER["_subtitle_filter"]("../../etc/passwd")



def test_subtitle_editing_phrases_are_recognized_as_media_assembly_tasks():
    assert is_media_assembly_task("Add subtitles to this video.")
    assert is_media_assembly_task("Burn captions into this movie.")
    assert is_media_assembly_task("Caption this documentary.")
    assert is_media_assembly_task("Subtitle this clip.")
    assert not is_media_assembly_task("Explain how subtitles are added to a video.")
