"""Command-line entry point: read a config file, run the pipeline, print a summary.

    python run_ftw.py config.json
    python run_ftw.py config.json --dry-run        # a few thousand fields, nothing cached
    python run_ftw.py config.json --overwrite      # redo AOIs whose outputs already exist

The config is JSON (or YAML, if PyYAML is installed). See config.example.json and the README.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import ftw_tier0 as ftw


def load_config(path: Path) -> dict:
    text = path.read_text()
    if path.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml
        except ImportError:
            raise SystemExit("YAML config needs PyYAML: pip install pyyaml (or use JSON)")
        return yaml.safe_load(text)
    return json.loads(text)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Fetch Fields of The World field boundaries for an AOI.")
    p.add_argument("config", type=Path, help="path to a JSON or YAML config file")
    p.add_argument("--dry-run", action="store_true", help="fetch only a few thousand fields into _dryrun/")
    p.add_argument("--overwrite", action="store_true", help="redo AOIs whose outputs already exist")
    p.add_argument("--force-refetch", action="store_true", help="ignore the candidate cache")
    args = p.parse_args(argv)

    if not args.config.exists():
        raise SystemExit(f"config not found: {args.config}")
    cfg = load_config(args.config)
    if args.dry_run:
        cfg.setdefault("query", {})["dry_run"] = True
    if args.overwrite:
        cfg.setdefault("output", {})["overwrite"] = True
    if args.force_refetch:
        cfg.setdefault("runtime", {})["force_refetch"] = True

    ftw.check_environment()
    results = ftw.run_pipeline(cfg)
    table = ftw.summarize(results)
    if not table.empty:
        print(table.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
