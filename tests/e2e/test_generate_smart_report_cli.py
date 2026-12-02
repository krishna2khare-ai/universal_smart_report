"""scripts/generate_smart_report.py runs the shared pipeline over files and folders (FR-PDF-01)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.smart_report import pipeline
from app.services.smart_report.pipeline import InputRejected, PipelineStageError, RejectionReason
from scripts import generate_smart_report as cli


@pytest.fixture
def batch(tmp_path):
    folder = tmp_path / "inputs"
    folder.mkdir()
    for name in ("a_report.pdf", "b_photo.png", "c_broken.pdf", "._a_report.pdf", ".DS_Store"):
        (folder / name).write_bytes(b"synthetic")
    return folder


def fake_pipeline(calls, tmp_path, fail_on="c_broken.pdf"):
    def run(path, *, include_explanations=True, original_filename=None, variants=None):
        calls.append((Path(path).name, include_explanations))
        if Path(path).suffix == ".png":
            raise InputRejected(RejectionReason.NOT_A_PDF, "Images are not accepted.")
        if Path(path).name == fail_on:
            raise PipelineStageError("unified extraction", "incomplete", client_error=True)
        overview = {"total_observations": 5, "normal": 3, "abnormal": 1, "unclassified": 1, "explained": 4}
        return pipeline.SmartReportResult(
            "doc-1", tmp_path / "doc-1.pdf", tmp_path / "doc-1.json",
            {"overview": overview, "processing_warnings": []},
        )
    return run


def test_folder_inputs_skip_hidden_files_and_report_each_outcome(batch, tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(pipeline, "generate_smart_report", fake_pipeline(calls, tmp_path))
    summary = tmp_path / "summary.json"

    exit_code = cli.main([str(batch), "--no-explanations", "--summary", str(summary)])

    assert [name for name, _ in calls] == ["a_report.pdf", "b_photo.png", "c_broken.pdf"]
    assert all(include is False for _, include in calls)
    assert exit_code == 1, "a failed input must make the run fail"
    report = json.loads(summary.read_text())
    assert report["counts"] == {"GENERATED": 1, "REJECTED": 1, "FAILED": 1}
    statuses = {Path(item["input"]).name: item["status"] for item in report["outcomes"]}
    assert statuses == {"a_report.pdf": "GENERATED", "b_photo.png": "REJECTED", "c_broken.pdf": "FAILED"}
    output = capsys.readouterr().out
    assert "REJECTED  b_photo.png: NOT_A_PDF" in output
    assert "FAILED    c_broken.pdf: unified extraction" in output


def test_rejections_alone_do_not_fail_the_run(batch, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, "generate_smart_report", fake_pipeline(calls, tmp_path, fail_on=None))

    assert cli.main([str(batch / "a_report.pdf"), str(batch / "b_photo.png")]) == 0
    assert calls == [("a_report.pdf", True), ("b_photo.png", True)]


def test_no_inputs_is_a_usage_error(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()

    assert cli.main([str(empty)]) == 2


def test_missing_file_is_reported_as_failed(tmp_path):
    outcome = cli.convert(tmp_path / "absent.pdf", include_explanations=False)

    assert outcome["status"] == "FAILED" and outcome["stage"] == "input"
