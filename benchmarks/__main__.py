"""Benchmark reading and writing GeoJSON files from a source checkout."""

import argparse
import gc
import json
import platform
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import ModuleType
from typing import Any

import orjson
import picogeojson

from .fixtures import WORKLOADS, check_output


LIBRARIES = ("picogeojson", "picogeojson-simple", "json", "geojson")


def measure(library: ModuleType, source: Path, destination: Path, *, simple: bool) -> tuple[float, float]:
    """Time one file round trip, including open and close on both sides."""
    gc.collect()
    start = perf_counter_ns()
    if library is picogeojson:
        obj = picogeojson.fromfile(source).raw
        parsed = perf_counter_ns()
        if simple:
            picogeojson.tofile(obj, destination, antimeridian_cutting=False, write_bbox=False)
        else:
            picogeojson.tofile(obj, destination)
    else:
        with source.open(encoding="utf-8") as stream:
            obj = library.load(stream)
        parsed = perf_counter_ns()
        with destination.open("w", encoding="utf-8") as stream:
            library.dump(obj, stream)
    saved = perf_counter_ns()
    return (parsed - start) / 1e6, (saved - parsed) / 1e6


def benchmark(workload: str, libraries: dict[str, ModuleType], runs: int) -> dict[str, Any]:
    names = list(libraries)
    samples = {name: {"read_ms": [], "write_ms": []} for name in names}
    outputs = {}
    with TemporaryDirectory() as directory:
        source = Path(directory) / "input.geojson"
        source.write_bytes(WORKLOADS[workload]())
        # Every read uses the same uncut file. Re-reading an output would
        # bypass most of the clipping work on subsequent writes.
        for i in range(runs + 1):
            first = i % len(names)
            for name in names[first:] + names[:first]:
                destination = source.with_name(f"{name}-{i}.geojson")
                read, write = measure(libraries[name], source, destination,
                                      simple=name == "picogeojson-simple")
                output = destination.read_bytes()
                destination.unlink()
                if i == 0:
                    check_output(workload, json.loads(output), clipped=name == "picogeojson")
                    outputs[name] = sha256(output).hexdigest()
                else:
                    if sha256(output).hexdigest() != outputs[name]:
                        raise ValueError(f"{name} output changed between runs of {workload}")
                    samples[name]["read_ms"].append(read)
                    samples[name]["write_ms"].append(write)

        results = {}
        for name, times in samples.items():
            results[name] = {
                "read_ms": median(times["read_ms"]),
                "write_ms": median(times["write_ms"]),
                "samples": times,
                "output_sha256": outputs[name],
            }
        return {"bytes": source.stat().st_size, "sha256": sha256(source.read_bytes()).hexdigest(),
                "results": results}


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m benchmarks", description=__doc__)
    parser.add_argument("workload", nargs="?", choices=["all", *WORKLOADS], default="all")
    parser.add_argument("--library", choices=["all", *LIBRARIES], default="all",
                        help="picogeojson-simple disables antimeridian cutting and bbox output")
    parser.add_argument("--runs", type=int, default=12, help="measured rounds after one warm-up (default 12)")
    parser.add_argument("--json", action="store_true", help="emit metadata, hashes and individual timings as JSON")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")

    names = LIBRARIES if args.library == "all" else [args.library]
    try:
        libraries = {name: picogeojson if name == "picogeojson-simple" else import_module(name) for name in names}
    except ModuleNotFoundError as error:
        parser.error(f"{error}. Run python -m pip install -r benchmarks/requirements.txt")
    versions = {"orjson": orjson.__version__}
    versions.update({lib.__name__: lib.__version__ for lib in libraries.values() if lib is not json})
    python = f"{platform.python_implementation()} {platform.python_version()}"
    system = platform.platform()
    if not args.json:
        print(python, system, ", ".join(f"{k} {v}" for k, v in versions.items()))
        print(f"Median timings over {args.runs} measured rounds after one warm-up")
        print(f"{'Workload':<15} {'Configuration':<18} {'Read (ms)':>12} {'Write (ms)':>12}")
    cases = WORKLOADS if args.workload == "all" else [args.workload]
    results = {}
    for case in cases:
        results[case] = benchmark(case, libraries, args.runs)
        if not args.json:
            for name, row in results[case]["results"].items():
                print(f"{case:<15} {name:<18} {row['read_ms']:12.3f} {row['write_ms']:12.3f}", flush=True)
    if args.json:
        print(json.dumps({"python": python, "platform": system, "versions": versions,
                          "runs": args.runs, "workloads": results}, indent=2))


if __name__ == "__main__":
    main()
