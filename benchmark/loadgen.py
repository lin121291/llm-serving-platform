"""簡單的負載產生器，用來觸發擴縮與告警。效能數字請用 run.sh 量測。"""
import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request


def run(url: str, model: str, concurrency: int, duration: float, max_tokens: int = 64) -> tuple[int, int]:
    """維持固定併發數直到時間結束，回傳 (成功數, 失敗數)。"""
    body = json.dumps({"model": model, "prompt": "Hello " * 64, "max_tokens": max_tokens}).encode()
    deadline = time.monotonic() + duration
    lock = threading.Lock()
    counts = {True: 0, False: 0}

    def worker() -> None:
        while time.monotonic() < deadline:
            request = urllib.request.Request(
                f"{url}/v1/completions", data=body, headers={"Content-Type": "application/json"}
            )
            try:
                with urllib.request.urlopen(request, timeout=300) as response:
                    response.read()
                success = True
            except (urllib.error.URLError, OSError):
                success = False
                time.sleep(0.1)
            with lock:
                counts[success] += 1

    threads = [threading.Thread(target=worker) for _ in range(concurrency)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return counts[True], counts[False]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--concurrency", type=int, required=True)
    parser.add_argument("--duration", type=float, required=True, help="秒")
    args = parser.parse_args()
    ok, failed = run(args.url, args.model, args.concurrency, args.duration)
    print(f"ok={ok} failed={failed}")
    return 0 if ok and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
