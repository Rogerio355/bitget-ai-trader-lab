"""Painel global unificado SOMENTE LEITURA consolidando todas as branches paper-state/*.

Não altera nenhuma branch de scanner existente; lê snapshots locais extraídos de cada branch
`paper-state/*` e gera `reports/paper_unified/COMPARATIVO_GLOBAL.md` e `comparativo_global.json`.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.c43_scanner import _canonical_sha256

PROFILE_IDS: tuple[str, ...] = ("reference_50_5x", "reference_20_5x", "reference_50_5x_1pct")
INITIAL_CAPITAL: dict[str, float] = {
    "reference_50_5x": 50.0,
    "reference_20_5x": 20.0,
    "reference_50_5x_1pct": 50.0,
}


@dataclass(frozen=True)
class ScannerBranchSpec:
    """Mapeamento canônico de um scanner paper trading read-only."""

    branch: str
    reports_rel: str
    state_rel: str
    cron_utc: str
    family: str
    timeframe: str = "2H"


DEFAULT_SCANNER_SPECS: tuple[ScannerBranchSpec, ...] = (
    ScannerBranchSpec(
        "paper-state/c43-short-2h",
        "reports/paper_c43_short_2h",
        "state/paper_c43_short_2h",
        "5 */2 * * *",
        "CANDLES",
        "2H",
    ),
    ScannerBranchSpec(
        "paper-state/c09-short-2h",
        "reports/paper_c09_short_2h",
        "state/paper_c09_short_2h",
        "10 */2 * * *",
        "CANDLES",
        "2H",
    ),
    ScannerBranchSpec(
        "paper-state/s43-short-2h",
        "reports/paper_s43_short_2h",
        "state/paper_s43_short_2h",
        "15 */2 * * *",
        "OSCILLATOR",
        "2H",
    ),
    ScannerBranchSpec(
        "paper-state/combined-1c-1o-2h",
        "reports/paper_combined_1c_1o_2h",
        "state/paper_combined_1c_1o_2h",
        "20 */2 * * *",
        "COMBINED_1C_1O",
        "2H",
    ),
    ScannerBranchSpec(
        "paper-state/s60-short-2h",
        "reports/paper_s60_short_2h",
        "state/paper_s60_short_2h",
        "25 */2 * * *",
        "ICHIMOKU",
        "2H",
    ),
    ScannerBranchSpec(
        "paper-state/s32-short-2h",
        "reports/paper_s32_short_2h",
        "state/paper_s32_short_2h",
        "30 */2 * * *",
        "MA_TRIPLE",
        "2H",
    ),
    ScannerBranchSpec(
        "paper-state/c43-ls-2h",
        "reports/paper_c43_ls_2h",
        "state/paper_c43_ls_2h",
        "35 */2 * * *",
        "CANDLES_LS",
        "2H",
    ),
    ScannerBranchSpec(
        "paper-state/c34-long-30m",
        "reports/paper_c34_long_30m",
        "state/paper_c34_long_30m",
        "02,32 * * * *",
        "CANDLES_LONG",
        "30m",
    ),
    ScannerBranchSpec(
        "paper-state/c51-short-30m",
        "reports/paper_c51_short_30m",
        "state/paper_c51_short_30m",
        "07,37 * * * *",
        "CANDLES_SHORT",
        "30m",
    ),
    ScannerBranchSpec(
        "paper-state/c35-short-30m",
        "reports/paper_c35_short_30m",
        "state/paper_c35_short_30m",
        "12,42 * * * *",
        "CANDLES_HYBRID",
        "30m",
    ),
    ScannerBranchSpec(
        "paper-state/c43-ls-12h",
        "reports/paper_c43_ls_12h",
        "state/paper_c43_ls_12h",
        "40 */12 * * *",
        "CANDLES_HTF",
        "12H",
    ),
    ScannerBranchSpec(
        "paper-state/s32-ls-6h",
        "reports/paper_s32_ls_6h",
        "state/paper_s32_ls_6h",
        "50 */6 * * *",
        "MA_TRIPLE_HTF",
        "6H",
    ),
    ScannerBranchSpec(
        "paper-state/s14-ls-6h",
        "reports/paper_s14_ls_6h",
        "state/paper_s14_ls_6h",
        "55 */6 * * *",
        "MA_CROSS_HTF",
        "6H",
    ),
    ScannerBranchSpec(
        "paper-state/c05-long-4h",
        "reports/paper_c05_long_4h",
        "state/paper_c05_long_4h",
        "22 */4 * * *",
        "CANDLES_LONG_HTF",
        "4H",
    ),
    ScannerBranchSpec(
        "paper-state/e2-htf-only-shadow",
        "reports/paper_e2_htf_only_shadow",
        "state/paper_e2_htf_only_shadow",
        "33 */2 * * *",
        "ENSEMBLE_HTF_SHADOW",
        "4H+6H",
    ),
    ScannerBranchSpec(
        "paper-state/c05-long-hybrid-swing5-4h",
        "reports/paper_c05_long_hybrid_swing5_4h",
        "state/paper_c05_long_hybrid_swing5_4h",
        "41 */4 * * *",
        "CANDLES_LONG_HTF_SHADOW",
        "4H",
    ),
    ScannerBranchSpec(
        "paper-state/c43-ls-cap50-2h",
        "reports/paper_c43_ls_cap50_2h",
        "state/paper_c43_ls_cap50_2h",
        "49 */2 * * *",
        "CANDLES_LS_CAP50_SHADOW",
        "2H",
    ),
    ScannerBranchSpec(
        "paper-state/c01-long-8h",
        "reports/paper_c01_long_8h",
        "state/paper_c01_long_8h",
        "11 */8 * * *",
        "CANDLES_LONG_8H_SHADOW",
        "8H",
    ),
    ScannerBranchSpec(
        "paper-state/s54-long-8h",
        "reports/paper_s54_long_8h",
        "state/paper_s54_long_8h",
        "23 */8 * * *",
        "VOLATILITY_LONG_8H_SHADOW",
        "8H",
    ),
    ScannerBranchSpec(
        "paper-state/port-all-4-plus-c01",
        "reports/paper_port_all_4_plus_c01",
        "state/paper_port_all_4_plus_c01",
        "43 */2 * * *",
        "PORTFOLIO_SHADOW",
        "2H-8H",
    ),
    ScannerBranchSpec(
        "paper-state/port-all-6-notional-1-5x",
        "reports/paper_port_all_6_notional_1_5x",
        "state/paper_port_all_6_notional_1_5x",
        "53 */2 * * *",
        "PORTFOLIO_CAP_SHADOW",
        "2H-8H",
    ),
)


def _compute_pf_and_er(trades_csv: Path, profile_id: str) -> tuple[float | None, float | None, int]:
    """Calcula Profit Factor e E[R] exatos a partir de trades_history.csv quando disponível."""
    if not trades_csv.exists():
        return None, None, 0
    pnls: list[float] = []
    rs: list[float] = []
    with trades_csv.open(encoding="utf-8") as fp:
        for row in csv.DictReader(fp):
            if row.get("profile_id") != profile_id:
                continue
            try:
                pnl = float(row.get("net_pnl_usdt", 0.0) or 0.0)
            except ValueError:
                continue
            pnls.append(pnl)
            r_raw = row.get("r_multiple")
            if r_raw not in (None, ""):
                try:
                    rs.append(float(r_raw))
                except ValueError:
                    pass
            else:
                try:
                    risk_val = float(row.get("risk_usdt", 0.0) or 0.0)
                    if risk_val > 0.0:
                        rs.append(pnl / risk_val)
                except ValueError:
                    pass
    if not pnls:
        return None, None, 0
    wins = sum(x for x in pnls if x > 0.0)
    losses = abs(sum(x for x in pnls if x < 0.0))
    pf = round(wins / losses, 4) if losses > 0.0 else None
    er = round(sum(rs) / len(rs), 4) if rs else None
    return pf, er, len(pnls)


def _verify_sha256(state_dir: Path) -> bool | None:
    state_file = state_dir / "scanner_state.json"
    sha_file = state_dir / "scanner_state.sha256"
    if not state_file.exists() or not sha_file.exists():
        return None
    state_obj = json.loads(state_file.read_text(encoding="utf-8"))
    embedded = state_obj.get("state_sha256")
    actual = _canonical_sha256(state_obj)
    expected = sha_file.read_text(encoding="utf-8").strip().split()[0]
    if embedded is not None and embedded != expected:
        return False
    return actual == expected


def build_unified_snapshot(
    *,
    snapshots_root: Path,
    specs: tuple[ScannerBranchSpec, ...] = DEFAULT_SCANNER_SPECS,
    generated_utc: str | None = None,
) -> dict[str, Any]:
    """Consolida os diretórios de cada branch paper-state/* em payload estruturado único."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    ts_utc = generated_utc or datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    scanners: list[dict[str, Any]] = []

    for spec in specs:
        slug = spec.branch.split("/")[-1]
        base = snapshots_root / slug
        rdir = base / spec.reports_rel
        sdir = base / spec.state_rel
        status_path = rdir / "latest_status.json"
        state_path = sdir / "scanner_state.json"
        if not status_path.exists() or not state_path.exists():
            continue

        status = json.loads(status_path.read_text(encoding="utf-8"))
        state = json.loads(state_path.read_text(encoding="utf-8"))
        trades_csv = rdir / "trades_history.csv"
        sha_ok = _verify_sha256(sdir)

        profiles_out: dict[str, dict[str, Any]] = {}
        for pid in PROFILE_IDS:
            ps = state.get("profiles", {}).get(pid, {})
            open_pos = ps.get("open_positions", [])
            open_margin = sum(float(op.get("margin_usdt", 0.0)) for op in open_pos)
            cash = float(ps.get("cash_usdt", INITIAL_CAPITAL[pid]))
            equity = round(cash + open_margin, 4)
            cap = INITIAL_CAPITAL[pid]
            ret_pct = round(100.0 * (equity - cap) / cap, 2)
            pf, er, csv_tr = _compute_pf_and_er(trades_csv, pid)
            closed_cnt = int(ps.get("closed_trades_count", csv_tr))
            wins_cnt = int(ps.get("winning_trades_count", 0))
            wr_pct = round(100.0 * wins_cnt / closed_cnt, 1) if closed_cnt > 0 else 0.0
            profiles_out[pid] = {
                "capital_usdt": cap,
                "equity_usdt": equity,
                "net_return_pct": ret_pct,
                "open_positions_count": len(open_pos),
                "closed_trades_count": closed_cnt,
                "win_rate_pct": wr_pct,
                "profit_factor": pf,
                "expectancy_r": er,
                "max_drawdown_pct": round(float(ps.get("max_drawdown_pct", 0.0)), 2),
                "total_real_funding_usdt": round(float(ps.get("total_real_funding_usdt", 0.0)), 4),
                "liquidations_count": int(ps.get("liquidations_count", 0)),
            }

        scanners.append(
            {
                "strategy": status.get("strategy", slug),
                "family": spec.family,
                "timeframe": status.get("timeframe", spec.timeframe),
                "branch": spec.branch,
                "cron_utc": spec.cron_utc,
                "last_closed_2h_close_utc": (
                    status.get("last_closed_bar_close_utc")
                    or status.get("last_closed_2h_close_utc", "")
                ),
                "updated_utc": status.get("updated_utc", ""),
                "cycles_completed": int(status.get("cycles_completed", 0)),
                "symbols_scanned": int(
                    status.get("symbols_scanned_with_closed_bar")
                    or status.get("symbols_scanned_with_closed_2h", 0)
                ),
                "signals_detected_last_bar": int(status.get("signals_detected_count", 0)),
                "forming_bars_discarded": int(status.get("forming_bars_discarded", 0)),
                "sha256_verified": sha_ok,
                "state_sha256_short": str(status.get("state_sha256", ""))[:16],
                "profiles": profiles_out,
            }
        )

    return {
        "generated_utc": ts_utc,
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "scanners_count": len(scanners),
        "scanners": scanners,
    }


def _fmt_opt(val: float | None, fmt: str = ".2f") -> str:
    return "—" if val is None else format(val, fmt)


def write_unified_reports(payload: dict[str, Any], output_dir: Path) -> None:
    """Exporta COMPARATIVO_GLOBAL.md e comparativo_global.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "comparativo_global.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )

    lines: list[str] = [
        "# Painel Global Unificado — Scanners Paper Trading `HTF`, `2H` & `30m` (Read-Only)",
        "",
        f"- **Gerado em (UTC):** `{payload['generated_utc']}`",
        f"- **Scanners consolidados:** `{payload['scanners_count']}`",
        "- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)",
        "- **Fonte:** branches `paper-state/*` (descoberta automática, sem modificar scanners)",
        "",
        "## 1. Saúde Operacional dos Scanners",
        "",
        (
            "| Scanner | TF | Família | Cron (UTC) | Último Candle | Ciclos | Moedas | "
            "Sinais | Forming Desc. | SHA-256 |"
        ),
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in payload["scanners"]:
        sha_flag = "OK" if s["sha256_verified"] is True else (
            "FALHA" if s["sha256_verified"] is False else "N/A"
        )
        tf_val = s.get("timeframe", "2H")
        lines.append(
            f"| `{s['strategy']}` | `{tf_val}` | `{s['family']}` | `{s['cron_utc']}` | "
            f"`{s['last_closed_2h_close_utc']}` | {s['cycles_completed']} | "
            f"{s['symbols_scanned']} | {s['signals_detected_last_bar']} | "
            f"{s['forming_bars_discarded']} | `{sha_flag}` |"
        )

    for sec_num, (pid, label) in enumerate(
        (
            ("reference_50_5x", "Perfil `reference_50_5x` (US\\$ 50,00 · 5x · risco 2%)"),
            ("reference_20_5x", "Perfil `reference_20_5x` (US\\$ 20,00 · 5x · risco 2%)"),
            ("reference_50_5x_1pct", "Perfil `reference_50_5x_1pct` (US\\$ 50,00 · 5x · risco 1%)"),
        ),
        start=2,
    ):
        lines.extend(
            [
                "",
                f"## {sec_num}. Comparativo — {label}",
                "",
                (
                    "| Scanner | Equity Atual | Ret. Líq. | Abertas | Fechados | PF | `E[R]` | "
                    "Funding Real | Max DD | Liq. |"
                ),
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for s in payload["scanners"]:
            p = s["profiles"][pid]
            lines.append(
                f"| `{s['strategy']}` | US\\$ {p['equity_usdt']:.2f} | "
                f"{p['net_return_pct']:+.2f}% | {p['open_positions_count']}/2 | "
                f"{p['closed_trades_count']} | {_fmt_opt(p['profit_factor'], '.4f')} | "
                f"{_fmt_opt(p['expectancy_r'], '+.4f')} | "
                f"{p['total_real_funding_usdt']:+.4f} | {p['max_drawdown_pct']:.2f}% | "
                f"{p['liquidations_count']} |"
            )

    (output_dir / "COMPARATIVO_GLOBAL.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
