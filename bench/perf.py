"""Runs one EvalScope load test. The key comes from the environment, so it never appears in a process list."""

import json
import os
import sys

from evalscope.perf.arguments import Arguments
from evalscope.perf.main import run_perf_benchmark

if __name__ == "__main__":
    run_perf_benchmark(Arguments(**json.load(sys.stdin), api_key=os.environ["BENCH_API_KEY"]))
