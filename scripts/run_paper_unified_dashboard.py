"""CLI do painel global unificado SOMENTE LEITURA consolidando branches paper-state/*."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.unified_dashboard import (
    DEFAULT_SCANNER_SPECS,
    build_unified_snapshot,
    write_unified_reports,
)


def _fetch_branches_to_dir(target_root: Path) -> list[str]:
    """Faz fetch read-only de cada branch paper-state/* existente no origin."""
    fetched: list[str] = []
    for spec in DEFAULT_SCANNER_SPECS:
        slug = spec.branch.split("/")[-1]
        chk = subprocess.run(
            ["git", "ls-remote", "--exit-code", "--heads", "origin", spec.branch],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if chk.returncode != 0:
            continue
        subprocess.run(["git", "fetch", "-q", "origin", spec.branch], check=True)
        dest = target_root / slug
        dest.mkdir(parents=True, exist_ok=True)
        archive = subprocess.Popen(
            ["git", "archive", "FETCH_HEAD", spec.reports_rel, spec.state_rel],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(["tar", "-x", "-C", str(dest)], stdin=archive.stdout, check=True)
        if archive.stdout is not None:
            archive.stdout.close()
        archive.wait()
        fetched.append(spec.branch)
    return fetched


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    parser = argparse.ArgumentParser(
        description="Consolida todas as branches paper-state/* em COMPARATIVO_GLOBAL.md e JSON."
    )
    parser.add_argument(
        "--snapshots-root",
        default=None,
        help="Opcional: diretório local com subpastas por branch (padrão = fetch do origin).",
    )
    parser.add_argument("--output-dir", default="reports/paper_unified")
    args = parser.parse_args()

    tmp_dir: Path | None = None
    try:
        if args.snapshots_root:
            root = Path(args.snapshots_root)
            fetched = []
        else:
            tmp_dir = Path(tempfile.mkdtemp(prefix="paper_unified_"))
            root = tmp_dir
            fetched = _fetch_branches_to_dir(root)

        payload = build_unified_snapshot(snapshots_root=root)
        write_unified_reports(payload, Path(args.output_dir))
        summary = {
            "generated_utc": payload["generated_utc"],
            "live_trading_enabled": payload["live_trading_enabled"],
            "scanners_count": payload["scanners_count"],
            "fetched_branches": fetched,
            "output_dir": args.output_dir,
        }
        print(json.dumps(summary, indent=2, sort_keys=True))
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
