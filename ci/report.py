#!/usr/bin/env python3
"""Build the GitHub Pages report from the per-run results.

Usage: report.py RESULTS_DIR RELEASES_JSON SITE_DIR [SCENARIOS_DIR]

RESULTS_DIR holds one folder per run, named <release>__<compiler>, each
with one folder per scenario (metrics.csv, meta.json, run_log_tail.txt).
RELEASES_JSON lists the tested releases, newest first.
"""

import csv
import html
import json
import os
import shutil
import sys
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402

CATEGORIES = [
    ("water_balance", "Water balance"),
    ("plants", "Plants"),
    ("crops", "Crops"),
    ("nutrients", "Nutrients"),
    ("sediment", "Sediment"),
    ("carbon", "Carbon"),
]
# variables drawn as yearly time series (the rest appear in the tables)
SERIES = {
    "water_balance": ["precip", "et", "wateryld", "surq_gen", "perc", "sw_ave"],
    "plants": ["lai", "bioms", "yield", "strsw", "strsn"],
    "crops": None,                       # all crops
    "nutrients": ["nuptake", "denit", "lat3no3", "tileno3", "surqsolp", "sedorgn"],
    "sediment": ["sedyld"],
    "carbon": ["org_soilc", "org_resc", "org_plc"],
}
COMPILERS = ["gnu", "ifx"]
TITLE = "SWAT+ Releases vs. Scenarios Tests"
DIFF_WARN = 1.0     # percent: highlight differences above this
COLORS = plt.get_cmap("tab10").colors


def esc(s):
    return html.escape(str(s))


def fmt(x):
    if x is None:
        return ""
    a = abs(x)
    if a == 0:
        return "0"
    if a >= 1000:
        return f"{x:,.0f}"
    if a >= 1:
        return f"{x:.2f}"
    return f"{x:.4g}"


def load(results_dir, releases):
    """runs: list of run dicts in display order; data[sc][run_id] -> metrics."""
    runs, data, meta = [], defaultdict(dict), defaultdict(dict)
    for rel in releases:
        for comp in COMPILERS:
            run_id = f"{rel}__{comp}"
            d = os.path.join(results_dir, run_id)
            run = {"id": run_id, "release": rel, "compiler": comp,
                   "available": os.path.isdir(d)}
            runs.append(run)
            if not run["available"]:
                continue
            for sc in sorted(os.listdir(d)):
                sd = os.path.join(d, sc)
                mf = os.path.join(sd, "meta.json")
                if not os.path.isfile(mf):
                    continue
                m = json.load(open(mf))
                tail = os.path.join(sd, "run_log_tail.txt")
                m["log_tail"] = open(tail, errors="replace").read() if os.path.exists(tail) else ""
                meta[sc][run_id] = m
                metrics = defaultdict(lambda: defaultdict(dict))
                mc = os.path.join(sd, "metrics.csv")
                if os.path.exists(mc):
                    for r in csv.DictReader(open(mc)):
                        metrics[(r["category"], r["variable"])]["unit"] = r["unit"]
                        metrics[(r["category"], r["variable"])][r["year"]] = float(r["value"])
                data[sc][run_id] = metrics
    return runs, data, meta


def style_of(run, releases):
    i = releases.index(run["release"])
    return {"color": COLORS[i % len(COLORS)],
            "linestyle": "-" if run["compiler"] == "gnu" else "--",
            "label": f'{run["release"]} {run["compiler"]}'}


def line_style(run, releases):
    # GNU: wide, translucent; ifx: thin and dashed on top, so identical
    # results still show both lines
    st = style_of(run, releases)
    if run["compiler"] == "gnu":
        st.update(linewidth=2.6, alpha=0.55)
    else:
        st.update(linewidth=1.2, zorder=3)
    return st


def nonzero(cat, var, runs_ok, sdata):
    """True if the variable is non-zero in any run (yearly or aa)."""
    for r in runs_ok:
        m = sdata[r["id"]].get((cat, var), {})
        if any(v != 0 for k, v in m.items() if k != "unit"):
            return True
    return False


LEGEND_ENTRY_IN = 2.1      # approximate width of one legend entry (inches)


def add_legend(fig, handles, labels=None):
    """Legend below the plots, wrapped to the figure width."""
    if not handles:
        return
    width = fig.get_size_inches()[0]
    ncol = max(1, min(len(handles), int(width // LEGEND_ENTRY_IN)))
    kw = {"loc": "outside lower center", "ncol": ncol, "fontsize": 8, "frameon": False}
    if labels is None:
        fig.legend(handles=handles, **kw)
    else:
        fig.legend(handles, labels, **kw)


def save(fig, path):
    # bbox_inches="tight" grows the image to include everything drawn,
    # so legends and titles are never clipped
    fig.savefig(path, dpi=110, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


def bar_legend(fig, runs_ok, releases):
    from matplotlib.patches import Patch
    handles = [Patch(facecolor=style_of(r, releases)["color"], edgecolor="white",
                     hatch="" if r["compiler"] == "gnu" else "//",
                     label=style_of(r, releases)["label"]) for r in runs_ok]
    add_legend(fig, handles)


def value_limits(vals):
    """y-axis range around the values (not from zero), so that small
    differences between runs are visible."""
    lo, hi = min(vals), max(vals)
    span = hi - lo
    pad = span * 0.3 if span > 0 else (abs(hi) * 0.02 or 1.0)
    ymin, ymax = lo - pad, hi + pad
    if lo >= 0 and ymin < 0:          # don't go below zero for positive data
        ymin = 0.0
    return ymin, ymax


def plot_series(path, cat, variables, runs_ok, sdata, releases):
    n = len(variables)
    cols = 2 if n > 1 else 1
    rows = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(max(6.2 * cols, 8.5), 2.7 * rows),
                             squeeze=False, constrained_layout=True)
    for k, var in enumerate(variables):
        ax = axes[k // cols][k % cols]
        unit = ""
        for run in runs_ok:
            m = sdata[run["id"]].get((cat, var))
            if not m:
                continue
            unit = m.get("unit", "")
            ys = sorted((int(y), v) for y, v in m.items() if y not in ("aa", "unit"))
            if ys:
                ax.plot([y for y, _ in ys], [v for _, v in ys],
                        **line_style(run, releases))
        ax.set_title(f"{var} [{unit}]", fontsize=10, loc="left")
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.grid(alpha=0.3)
        ax.tick_params(labelsize=8)
    for k in range(n, rows * cols):
        axes[k // cols][k % cols].axis("off")
    handles, labels = axes[0][0].get_legend_handles_labels()
    add_legend(fig, handles, labels)
    save(fig, path)


def plot_aa_bars(path, cat, variables, runs_ok, sdata, releases):
    """One small bar chart per variable: average-annual value per run."""
    n = len(variables)
    cols = min(4, n)
    rows = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(max(3.3 * cols, 8.5), 2.4 * rows),
                             squeeze=False, constrained_layout=True)
    for k, var in enumerate(variables):
        ax = axes[k // cols][k % cols]
        vals, colors, hatches, unit = [], [], [], ""
        for run in runs_ok:
            m = sdata[run["id"]].get((cat, var), {})
            unit = m.get("unit", unit)
            vals.append(m.get("aa", 0.0))
            colors.append(style_of(run, releases)["color"])
            hatches.append("" if run["compiler"] == "gnu" else "//")
        bars = ax.bar(range(len(vals)), vals, color=colors)
        for b, h in zip(bars, hatches):
            b.set_hatch(h)
            b.set_edgecolor("white")
        ax.set_ylim(*value_limits(vals))
        ax.set_title(f"{var} [{unit}]", fontsize=9, loc="left")
        ax.set_xticks([])
        ax.tick_params(labelsize=7)
        ax.grid(axis="y", alpha=0.3)
    for k in range(n, rows * cols):
        axes[k // cols][k % cols].axis("off")
    bar_legend(fig, runs_ok, releases)
    save(fig, path)


CSS = """
:root{--bg:#fff;--fg:#1d2329;--muted:#5f6b76;--line:#dde3e8;--head:#f3f6f8;
--ok:#1a7f37;--bad:#cf222e;--warn:#9a6700;--warnbg:#fff8c5;--badbg:#ffebe9;--link:#0969da}
html{color-scheme:light}
body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px 64px}
a{color:var(--link)}h1{font-size:1.6rem;margin:.2em 0}
h2{font-size:1.25rem;margin-top:2em;border-bottom:1px solid var(--line);padding-bottom:.2em}
h3{font-size:1.05rem;margin-top:1.4em}.muted{color:var(--muted)}
.scroll{overflow-x:auto}table{border-collapse:collapse;font-size:13px;margin:.5em 0}
th,td{border:1px solid var(--line);padding:3px 8px;text-align:right;white-space:nowrap}
th{background:var(--head);font-weight:600}td.l,th.l{text-align:left}
.ok{color:var(--ok);font-weight:600}.bad{color:var(--bad);font-weight:600}
td.d-warn{background:var(--warnbg)}td.d-bad{background:var(--badbg)}
.diff{display:block;font-size:11px;color:var(--muted)}
img{max-width:100%;height:auto}nav a{margin-right:1em}
header.bar{position:sticky;top:0;z-index:3;background:var(--bg);
padding:8px 0 6px;border-bottom:1px solid var(--line)}
header.bar h1{font-size:1.35rem;margin:0 0 2px}
nav.jump{display:flex;flex-wrap:wrap;gap:2px 0;font-size:14px}
h2{scroll-margin-top:96px}
/* first column(s) stay in place while the rest of a wide table scrolls */
.s1,.s2{position:sticky;z-index:1;background:var(--bg)}
th.s1,th.s2{background:var(--head)}
.s1{left:0;min-width:9.5em;max-width:9.5em;overflow:hidden;text-overflow:ellipsis}
.s2{left:calc(9.5em + 17px);min-width:4.5em;max-width:4.5em}
table:not(:has(.s2)) .s1{min-width:0;max-width:none}
.s2,table:not(:has(.s2)) .s1{box-shadow:inset -1px 0 0 var(--line),2px 0 3px -1px rgba(0,0,0,.12)}
details pre{font-size:12px;background:var(--head);padding:8px;overflow-x:auto}
"""


def page(title, body):
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8>"
            f"<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{esc(title)}</title><style>{CSS}</style></head>"
            f"<body><main>{body}</main></body></html>")


def status_cell(m):
    if m is None:
        return "<td class=muted>–</td>"
    cls = "ok" if m["status"] == "ok" else "bad"
    patch = m.get("input_patch")
    mark = f"<sup title='{esc(patch)}'>*</sup>" if patch else ""
    return (f"<td class={cls}>{esc(m['status'])}{mark}"
            f"<span class=diff>{m['runtime_s']} s</span></td>")


def patch_note(metas):
    patches = sorted({m["input_patch"] for m in metas if m.get("input_patch")})
    if not patches:
        return ""
    return ("<p class=muted style='font-size:13px'>* Scenario inputs adjusted for older "
            "releases: " + esc("; ".join(patches)) + ".</p>")


def run_header(runs):
    return "".join(f"<th>{esc(r['release'])}<br>{esc(r['compiler'])}</th>" for r in runs)


def aa_row(cat, var, runs_ok, sdata, ref):
    """Table row of average-annual values; each value after the reference
    run shows its % difference from it, highlighted above DIFF_WARN."""
    unit = next((sdata[r["id"]][(cat, var)].get("unit", "") for r in runs_ok
                 if (cat, var) in sdata[r["id"]]), "")
    refv = sdata[ref["id"]].get((cat, var), {}).get("aa")
    cells = []
    for r in runs_ok:
        v = sdata[r["id"]].get((cat, var), {}).get("aa")
        cls, note = "", ""
        if r is not ref and v is not None and refv is not None:
            if refv != 0:
                d = 100.0 * (v - refv) / abs(refv)
                note = f"<span class=diff>{d:+.1f}%</span>"
            else:
                d = 0.0 if v == 0 else float("inf")
                note = "<span class=diff>±0</span>" if v == 0 else "<span class=diff>new ≠0</span>"
            if abs(d) > 10 * DIFF_WARN:
                cls = " class=d-bad"
            elif abs(d) > DIFF_WARN:
                cls = " class=d-warn"
        cells.append(f"<td{cls}>{fmt(v)}{note}</td>")
    return (f"<tr><td class='l s1'>{esc(var)}</td><td class='l s2'>{esc(unit)}</td>"
            + "".join(cells) + "</tr>")


def diff_note(ref):
    return (f"The small number under each value is the difference from the newest "
            f"successful run ({esc(ref['release'])} {esc(ref['compiler'])}); differences "
            f"above {DIFF_WARN:g}% are highlighted yellow, above {10 * DIFF_WARN:g}% red.")


def _data_rows(path, skip=2):
    """Token lists of the data rows of a SWAT+ input file (after the title
    and header lines); rows that don't start with a number are ignored."""
    rows = []
    try:
        with open(path, errors="replace") as f:
            for k, line in enumerate(f):
                t = line.split()
                if k >= skip and t:
                    try:
                        float(t[0])
                    except ValueError:
                        continue
                    rows.append(t)
    except OSError:
        pass
    return rows


def _day_to_date(year, jday, end):
    from datetime import date, timedelta
    if jday == 0:                      # 0 = whole year
        return date(year, 12, 31) if end else date(year, 1, 1)
    return date(year, 1, 1) + timedelta(days=jday - 1)


def scenario_info(scen_dir):
    """Summary facts about a scenario from its input files."""
    info = {}
    hrus = _data_rows(os.path.join(scen_dir, "hru.con"))
    if hrus:
        info["hrus"] = len(hrus)
        try:
            names = open(os.path.join(scen_dir, "hru.con"),
                         errors="replace").readlines()[1].split()
            i = names.index("area")
            info["area_ha"] = sum(float(t[i]) for t in hrus if len(t) > i)
        except (ValueError, IndexError, OSError):
            pass
    sim = _data_rows(os.path.join(scen_dir, "time.sim"))
    if sim and len(sim[0]) >= 4:
        d0, y0, d1, y1 = (int(float(x)) for x in sim[0][:4])
        info["start"] = _day_to_date(y0, d0, end=False)
        info["end"] = _day_to_date(y1, d1, end=True)
        info["years"] = y1 - y0 + 1
        if len(sim[0]) >= 5:
            step = int(float(sim[0][4]))
            info["step"] = "daily" if step in (0, 1) else f"{1440 // step} min"
    prt = _data_rows(os.path.join(scen_dir, "print.prt"))
    if prt:
        info["nyskip"] = int(float(prt[0][0]))
    return info


def summary_section(info):
    if not info:
        return ""
    rows = []
    if "hrus" in info:
        rows.append(("HRUs", f"{info['hrus']:,}"))
    if "area_ha" in info:
        rows.append(("Area (sum of HRUs)", f"{info['area_ha']:,.2f} ha"))
    if "start" in info:
        rows.append(("Simulation period",
                     f"{info['start']:%Y-%m-%d} to {info['end']:%Y-%m-%d} "
                     f"({info['years']} years)"))
    if info.get("nyskip"):
        rows.append(("Warm-up years not printed", str(info["nyskip"])))
    if "step" in info:
        rows.append(("Time step", info["step"]))
    return ("<h2 id=summary>Summary</h2><table>"
            + "".join(f"<tr><th class=l>{esc(k)}</th><td class=l>{esc(v)}</td></tr>"
                      for k, v in rows)
            + "</table><p class=muted style='font-size:13px'>From the scenario's "
              "<code>hru.con</code>, <code>time.sim</code> and <code>print.prt</code>.</p>")


def scenario_page(sc, runs, sdata, smeta, releases, site, info=None):
    runs_ok = [r for r in runs if smeta.get(r["id"], {}).get("status") == "ok"]
    ref = runs_ok[0] if runs_ok else None
    img_dir = os.path.join(site, "img")
    os.makedirs(img_dir, exist_ok=True)

    # jump links to the sections that this page will have
    present = [(cat, label) for cat, label in CATEGORIES
               if any(c == cat for r in runs_ok for (c, _) in sdata[r["id"]])]
    jump = "".join(f"<a href='#{cat}'>{esc(label)}</a>" for cat, label in present)

    b = [f"<header class=bar><h1>Scenario {esc(sc)}</h1>"
         f"<nav class=jump><a href='index.html'>&larr; All scenarios</a>"
         f"{'<a href=#summary>Summary</a>' if info else ''}"
         f"<a href='#runs'>Runs</a>{jump}</nav></header>",
         summary_section(info),
         "<h2 id=runs>Runs</h2><div class=scroll><table><tr><th class='l s1'>Release</th>"
         + "".join(f"<th>{c}</th>" for c in COMPILERS) + "</tr>"]
    for rel in releases:
        b.append(f"<tr><td class='l s1'>{esc(rel)}</td>"
                 + "".join(status_cell(smeta.get(f"{rel}__{c}")) for c in COMPILERS)
                 + "</tr>")
    b.append("</table></div>")
    b.append(patch_note(smeta.values()))
    failed = [r for r in runs if r["id"] in smeta and smeta[r["id"]]["status"] != "ok"]
    for r in failed:
        b.append(f"<details><summary>{esc(r['release'])} {esc(r['compiler'])}: "
                 f"{esc(smeta[r['id']]['status'])} (exit {smeta[r['id']]['exit_code']}) – "
                 f"end of run log</summary><pre>{esc(smeta[r['id']]['log_tail'])}</pre></details>")

    if not runs_ok:
        b.append("<p class=bad>No run of this scenario finished, so there are no statistics.</p>")
        return page(f"{TITLE}: {sc}", "".join(b))

    b.append(f"<p class=muted>Average-annual values. {diff_note(ref)} "
             f"Solid lines and plain bars are GNU builds, dashed lines and hatched bars Intel (ifx). "
             f"The y axes of the bar charts are zoomed to the range of the values and "
             f"do not start at zero.</p>")

    for cat, label in CATEGORIES:
        variables = sorted({v for r in runs_ok for (c, v) in sdata[r["id"]] if c == cat},
                           key=lambda v: (v.endswith("_change"), v))
        if not variables:
            continue
        b.append(f"<h2 id={cat}>{esc(label)}</h2>")
        b.append("<div class=scroll><table><tr><th class='l s1'>Variable</th><th class='l s2'>Unit</th>"
                 + run_header(runs_ok) + "</tr>")
        for var in variables:
            b.append(aa_row(cat, var, runs_ok, sdata, ref))
        b.append("</table></div>")

        zero = [v for v in variables if not nonzero(cat, v, runs_ok, sdata)]
        if zero:
            b.append(f"<p class=muted style='font-size:13px'>Zero in every run (not plotted): "
                     f"{esc(', '.join(zero))}</p>")
        bars = [v for v in variables if not v.endswith("_change") and v not in zero]
        if bars:
            fn = f"{sc}_{cat}_aa.png"
            plot_aa_bars(os.path.join(img_dir, fn), cat, bars, runs_ok, sdata, releases)
            b.append(f"<h3>Average annual, by run</h3><img src='img/{fn}' "
                     f"alt='{esc(label)} average annual values per run'>")

        want = SERIES.get(cat)
        series = [v for v in variables if (want is None or v in want)
                  and v not in zero and any(len(sdata[r["id"]].get((cat, v), {})) > 2 for r in runs_ok)]
        if series:
            fn = f"{sc}_{cat}_yearly.png"
            plot_series(os.path.join(img_dir, fn), cat, series, runs_ok, sdata, releases)
            b.append(f"<h3>Yearly values</h3><img src='img/{fn}' alt='{esc(label)} yearly time series'>")
    return page(f"{TITLE}: {sc}", "".join(b))


def main():
    results_dir, releases_json, site = sys.argv[1:4]
    scenarios_dir = sys.argv[4] if len(sys.argv) > 4 else "scenarios"
    releases = json.load(open(releases_json))
    runs, data, meta = load(results_dir, releases)
    shutil.rmtree(site, ignore_errors=True)
    os.makedirs(os.path.join(site, "data"))

    scenarios = sorted(set(meta))
    for sc in scenarios:
        with open(os.path.join(site, f"{sc}.html"), "w") as f:
            f.write(scenario_page(sc, runs, data[sc], meta[sc], releases, site,
                                  scenario_info(os.path.join(scenarios_dir, sc))))

    # all values in one CSV for download
    with open(os.path.join(site, "data", "metrics.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "release", "compiler", "category", "variable",
                    "unit", "year", "value"])
        for sc in scenarios:
            for run_id, metrics in data[sc].items():
                rel, comp = run_id.split("__")
                for (cat, var), m in metrics.items():
                    for y, v in m.items():
                        if y != "unit":
                            w.writerow([sc, rel, comp, cat, var, m["unit"], y, v])
    with open(os.path.join(site, "data", "runs.json"), "w") as f:
        json.dump({sc: {k: {kk: vv for kk, vv in m.items() if kk != "log_tail"}
                        for k, m in meta[sc].items()} for sc in scenarios}, f, indent=1)

    # Mountain Time (MST/MDT), where the SWAT+ team works
    now = datetime.now(ZoneInfo("America/Denver")).strftime("%Y-%m-%d %H:%M %Z")
    repo = os.environ.get("SWATPLUS_REPO", "csu-owsi/swatplus")
    run_url = os.environ.get("RUN_URL", "")
    b = [f"<h1>{esc(TITLE)}</h1>",
         f"<p class=muted>Linux builds (GNU and Intel ifx) of the last {len(releases)} releases of "
         f"<a href='https://github.com/{esc(repo)}/releases'>{esc(repo)}</a>, run against every "
         f"scenario in <code>scenarios/</code>. Generated {now}"
         + (f" by <a href='{esc(run_url)}'>this workflow run</a>" if run_url else "") + ".</p>",
         "<h2>Run status</h2><div class=scroll><table><tr><th class='l s1'>Scenario</th>"
         + run_header(runs) + "</tr>"]
    for sc in scenarios:
        b.append(f"<tr><td class='l s1'><a href='{esc(sc)}.html'>{esc(sc)}</a></td>"
                 + "".join(status_cell(meta[sc].get(r["id"])) if r["available"]
                           else "<td class=muted>no build</td>" for r in runs) + "</tr>")
    b.append("</table></div>")
    b.append(patch_note(m for sc in scenarios for m in meta[sc].values()))

    b.append("<h2>Key average-annual results</h2>")
    keys = [("water_balance", "precip"), ("water_balance", "et"),
            ("water_balance", "wateryld"), ("plants", "yield"),
            ("nutrients", "nuptake"), ("sediment", "sedyld"),
            ("carbon", "org_soilc_change")]
    for sc in scenarios:
        ok = [r for r in runs if meta[sc].get(r["id"], {}).get("status") == "ok"]
        if not ok:
            continue
        b.append(f"<h3><a href='{esc(sc)}.html'>{esc(sc)}</a></h3>"
                 f"<p class=muted style='font-size:13px'>{diff_note(ok[0])}</p>"
                 "<div class=scroll><table>"
                 "<tr><th class='l s1'>Variable</th><th class='l s2'>Unit</th>" + run_header(ok) + "</tr>")
        for cat, var in keys:
            if any("aa" in data[sc][r["id"]].get((cat, var), {}) for r in ok):
                b.append(aa_row(cat, var, ok, data[sc], ok[0]))
        b.append("</table></div>")

    b.append("<h2>Data</h2><p><a href='data/metrics.csv'>metrics.csv</a> (all yearly and "
             "average-annual values) · <a href='data/runs.json'>runs.json</a> (run status "
             "and runtimes)</p>")
    with open(os.path.join(site, "index.html"), "w") as f:
        f.write(page(TITLE, "".join(b)))
    print(f"report written to {site} ({len(scenarios)} scenarios, {len(runs)} runs)")


if __name__ == "__main__":
    main()
