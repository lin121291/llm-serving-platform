"""把 llm-d-benchmark 的報告整理成 summary.csv 與 summary.md。"""
import argparse
import csv
import re
import statistics
import sys
from dataclasses import asdict, dataclass, fields
from itertools import groupby
from pathlib import Path

import yaml


@dataclass
class Row:
    max_num_seqs: int
    run: int
    stage: int
    concurrency: float
    failures: int
    output_tps: float
    ttft_p50: float | None
    ttft_p95: float | None
    tpot_mean: float | None
    itl_p95: float | None
    usd_per_million: float | None


def cost_per_million(hourly_usd: float, nodes: int, output_tokens_per_s: float) -> float | None:
    """每百萬 output token 的 GPU node 成本；沒有產出時回傳 None。"""
    if output_tokens_per_s <= 0:
        return None
    return hourly_usd * nodes / (output_tokens_per_s * 3600) * 1e6


def load_reports(root: Path, hourly_usd: float) -> list[Row]:
    """讀取 root/mns<N>/run<N>/ 底下所有 v0.2 報告，每個報告是一個負載階段。"""
    rows = []
    for path in root.rglob("benchmark_report_v0.2,_*.yaml"):
        label = re.search(r"mns(\d+)/run(\d+)/", path.relative_to(root).as_posix())
        if not label:
            sys.exit(f"無法從路徑判斷參數：{path}")
        report = yaml.safe_load(path.read_text())
        load = report["scenario"]["load"]["standardized"]
        aggregate = report["results"]["request_performance"]["aggregate"]
        ttft = aggregate["latency"]["time_to_first_token"]
        itl = aggregate["latency"]["inter_token_latency"]
        # ITL 只取 p95：一個 SSE chunk 含多個 token 時，多出的間隔會記成 0，平均值會偏低
        tpot = aggregate["latency"]["time_per_output_token"]
        tps = aggregate["throughput"]["output_token_rate"]["mean"]
        rows.append(Row(
            max_num_seqs=int(label[1]), run=int(label[2]),
            stage=load["stage"], concurrency=load["concurrency"],
            failures=aggregate["requests"].get("failures") or 0,
            output_tps=tps, ttft_p50=ttft.get("p50"), ttft_p95=ttft.get("p95"),
            tpot_mean=tpot.get("mean"), itl_p95=itl.get("p95"),
            usd_per_million=cost_per_million(hourly_usd, 1, tps),
        ))
    return sorted(rows, key=lambda r: (r.max_num_seqs, r.stage, r.run))


def spread(values: list[float | None], digits: int) -> str:
    """中位數（最小值–最大值）。"""
    present = [v for v in values if v is not None]
    if not present:
        return "—"
    middle, low, high = statistics.median(present), min(present), max(present)
    return f"{middle:.{digits}f} ({low:.{digits}f}–{high:.{digits}f})"


def to_markdown(rows: list[Row]) -> str:
    lines = [
        "數值為各次執行的中位數（最小值–最大值）。成本只計一個 GPU node。", "",
        "| max-num-seqs | 併發數 | 次數 | Output tokens/s | TTFT p50 (s) | TTFT p95 (s) | TPOT 平均 (ms) | ITL p95 (ms) | 每百萬 output token (USD) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for (mns, _), group in groupby(rows, key=lambda r: (r.max_num_seqs, r.stage)):
        g = list(group)
        ms = lambda values: [None if v is None else v * 1000 for v in values]
        lines.append("| " + " | ".join([
            str(mns), f"{g[0].concurrency:g}", str(len(g)),
            spread([r.output_tps for r in g], 1),
            spread([r.ttft_p50 for r in g], 2), spread([r.ttft_p95 for r in g], 2),
            spread(ms([r.tpot_mean for r in g]), 1), spread(ms([r.itl_p95 for r in g]), 1),
            spread([r.usd_per_million for r in g], 3),
        ]) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--hourly-usd", type=float, required=True, help="GPU node 每小時單價")
    parser.add_argument("--out", type=Path, help="摘要輸出目錄，預設與報告相同")
    args = parser.parse_args(argv)

    rows = load_reports(args.root, args.hourly_usd)
    if not rows:
        sys.exit(f"{args.root} 裡沒有報告")
    broken = [r for r in rows if r.failures]
    if broken:
        sys.exit("有請求失敗，這些結果要重跑：" + ", ".join(f"mns{r.max_num_seqs}/run{r.run}" for r in broken))

    out = args.out or args.root
    out.mkdir(parents=True, exist_ok=True)
    with (out / "summary.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, [x.name for x in fields(Row)])
        writer.writeheader()
        writer.writerows(asdict(r) for r in rows)
    (out / "summary.md").write_text(to_markdown(rows))
    print(to_markdown(rows))


if __name__ == "__main__":
    main()
