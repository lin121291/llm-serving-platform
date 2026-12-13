import csv
import shutil
from pathlib import Path

import pytest
import yaml

from benchmark.summarize import cost_per_million, load_reports, main

FIXTURE = Path(__file__).parent / "fixtures/report.yaml"
NAME = "benchmark_report_v0.2,_stage_1.yaml"


def place(root, mns=32, run=1, edit=None):
    """把 fixture 放到 run.sh 產生的目錄結構中，edit 可修改內容。"""
    target = root / f"mns{mns}/run{run}/workspace/results/x" / NAME
    target.parent.mkdir(parents=True)
    if edit is None:
        shutil.copy(FIXTURE, target)
    else:
        data = yaml.safe_load(FIXTURE.read_text())
        edit(data["results"]["request_performance"]["aggregate"])
        target.write_text(yaml.safe_dump(data))
    return root


def test_cost():
    assert cost_per_million(0.36, 1, 100) == pytest.approx(1.0)


def test_cost_without_throughput():
    assert cost_per_million(0.36, 1, 0) is None


def test_row_values(tmp_path):
    [row] = load_reports(place(tmp_path, mns=8, run=3), hourly_usd=0.36)
    assert (row.max_num_seqs, row.run, row.stage, row.concurrency) == (8, 3, 1, 32)
    assert (row.output_tps, row.ttft_p50, row.ttft_p95) == (100.0, 0.4, 0.9)
    assert (row.tpot_mean, row.itl_p95, row.failures) == (0.04, 0.03, 0)
    assert row.usd_per_million == pytest.approx(1.0)


def test_missing_percentile_is_none(tmp_path):
    root = place(tmp_path, edit=lambda a: a["latency"]["inter_token_latency"].pop("p95"))
    assert load_reports(root, hourly_usd=0.36)[0].itl_p95 is None


def test_empty_dir_fails(tmp_path):
    with pytest.raises(SystemExit):
        main([str(tmp_path), "--hourly-usd", "0.36"])


def test_failed_requests_abort(tmp_path):
    place(tmp_path, edit=lambda a: a["requests"].update(failures=2))
    with pytest.raises(SystemExit, match="失敗"):
        main([str(tmp_path), "--hourly-usd", "0.36"])


def test_summary_shows_min_and_max_across_runs(tmp_path, capsys):
    for run, tps in ((1, 90.0), (2, 100.0), (3, 110.0)):
        place(tmp_path, run=run, edit=lambda a: a["throughput"]["output_token_rate"].update(mean=tps))
    main([str(tmp_path), "--hourly-usd", "0.36"])
    assert len(list(csv.DictReader((tmp_path / "summary.csv").open()))) == 3
    assert "100.0 (90.0–110.0)" in (tmp_path / "summary.md").read_text()


def test_out_writes_summary_elsewhere(tmp_path):
    raw, out = tmp_path / "raw", tmp_path / "out"
    place(raw)
    main([str(raw), "--hourly-usd", "0.36", "--out", str(out)])
    assert (out / "summary.csv").exists() and not (raw / "summary.csv").exists()


def test_table_uses_tpot_instead_of_itl_mean(tmp_path):
    # 一個 SSE chunk 含多個 token 時，多出的 token 間隔會記成 0，把 ITL 平均拉低
    place(tmp_path)
    main([str(tmp_path), "--hourly-usd", "0.36"])
    table = (tmp_path / "summary.md").read_text()
    assert "TPOT 平均" in table and "ITL 平均" not in table and "40.0" in table
