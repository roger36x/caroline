#!/usr/bin/env python3
"""Environment probe and shared chart style helpers for chart-report."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PREFERRED_CJK_FONTS = [
    "Hiragino Sans GB",
    "PingFang SC",
    "Heiti TC",
    "STHeiti",
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "Microsoft YaHei",
    "SimHei",
    "Arial Unicode MS",
]

PALETTE = {
    "blue": "#2563eb",
    "red": "#dc2626",
    "amber": "#d97706",
    "green": "#059669",
    "purple": "#7c3aed",
    "slate": "#475569",
    "muted": "#64748b",
}


def candidate_pythons() -> list[str]:
    """Return deduplicated candidate Python paths in priority order."""
    raw = [
        sys.executable,
        shutil.which("python3"),
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
        "/usr/bin/python3",
    ]
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        if not item:
            continue
        p = str(Path(item))
        if p not in seen and os.path.isfile(p) and os.access(p, os.X_OK):
            seen.add(p)
            out.append(p)
    return out


def probe_python(python_path: str) -> dict | None:
    """Check whether python_path has matplotlib and find preferred CJK fonts."""
    code = (
        "import json, matplotlib, matplotlib.font_manager as fm\n"
        f"prefs = {PREFERRED_CJK_FONTS!r}\n"
        "avail = {f.name for f in fm.fontManager.ttflist}\n"
        "matched = [f for f in prefs if f in avail]\n"
        "print(json.dumps({'version': matplotlib.__version__, 'fonts': matched}))\n"
    )
    try:
        proc = subprocess.run(
            [python_path, "-c", code],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        info = json.loads(proc.stdout.strip().splitlines()[-1])
    except json.JSONDecodeError:
        return None
    return {
        "python": python_path,
        "matplotlib_version": info.get("version"),
        "cjk_fonts": info.get("fonts") or [],
        "recommended_font": (info.get("fonts") or [None])[0],
    }


def detect_environment() -> dict:
    """Locate the first usable Python interpreter with matplotlib and CJK font info."""
    checked = []
    for py in candidate_pythons():
        info = probe_python(py)
        checked.append({"python": py, "ok": info is not None})
        if info is not None:
            info["ok"] = True
            info["checked"] = checked
            return info
    return {
        "ok": False,
        "python": None,
        "matplotlib_version": None,
        "cjk_fonts": [],
        "recommended_font": None,
        "checked": checked,
    }


def apply_report_style(plt, font_override: str | None = None) -> str:
    """Apply Caroline report chart rcParams and return the selected primary font."""
    import matplotlib.font_manager as fm

    avail = {f.name for f in fm.fontManager.ttflist}
    fonts = []
    if font_override:
        fonts.append(font_override)
    fonts.extend(f for f in PREFERRED_CJK_FONTS if f in avail and f not in fonts)
    fonts.append("sans-serif")

    plt.rcParams.update(
        {
            "font.sans-serif": fonts,
            "axes.unicode_minus": False,
            "figure.facecolor": "#ffffff",
            "axes.facecolor": "#ffffff",
            "axes.edgecolor": "#cbd5e1",
            "axes.linewidth": 0.9,
            "grid.color": "#e2e8f0",
            "grid.linewidth": 0.7,
            "xtick.color": "#475569",
            "ytick.color": "#475569",
            "text.color": "#0f172a",
            "axes.titlesize": 12.2,
            "axes.titleweight": "bold",
            "axes.labelsize": 10.2,
            "xtick.labelsize": 9.3,
            "ytick.labelsize": 9.3,
            "legend.fontsize": 9.0,
        }
    )
    return fonts[0]


def clean_axis(ax, grid_axis: str = "y") -> None:
    """Remove top/right spines and apply subtle background gridlines."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis=grid_axis, alpha=0.8)
    ax.set_axisbelow(True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe for a Python with matplotlib and available CJK fonts.")
    parser.add_argument("--check", action="store_true", help="Print the detection result as JSON (default action).")
    parser.parse_args()

    res = detect_environment()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
