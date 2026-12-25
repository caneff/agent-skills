"""Tests for the cache walk that lists the review sidecars."""

import pytest
import sidecar_records as records


def test_find_sidecar_files_lists_one_level_and_skips_scratch_and_strays(tmp_path):
    for rel in (
        "skills/findings-spec-1.jsonl",
        "skills/dispositions-1.jsonl",
        "skills/review-spec-1.md",
        "scratch-x/findings-spec-2.jsonl",
        "skills/deep/findings-spec-3.jsonl",
        "findings-spec-4.jsonl",
    ):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    assert sorted(records.find_sidecar_files(tmp_path)) == [
        ("skills", "dispositions-1.jsonl"),
        ("skills", "findings-spec-1.jsonl"),
    ]


def test_find_sidecar_files_refuses_a_missing_cache(tmp_path):
    with pytest.raises(FileNotFoundError):
        records.find_sidecar_files(tmp_path / "absent")
