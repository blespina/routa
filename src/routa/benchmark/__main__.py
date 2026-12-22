"""Allow running the benchmark CLI with ``python -m routa.benchmark``."""

from routa.benchmark.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
