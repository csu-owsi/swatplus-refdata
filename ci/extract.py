#!/usr/bin/env python3
"""Extract summary statistics from one finished SWAT+ scenario run.

Usage: extract.py RUN_DIR OUT_CSV

Writes a long-format CSV with the columns
    category, variable, unit, year, value
where year is a calendar year or "aa" (average annual).

Categories: water_balance, plants, crops, nutrients, sediment, carbon.

Each scenario prints different output files (daily, yearly or average
annual; basin or HRU level), so every category is read from the best
source that exists:
    basin_*_yr  >  hru_*_yr (area-weighted)  >  *_day aggregated per year
for the yearly values, and
    basin_*_aa  >  hru_*_aa (area-weighted)  >  mean of the yearly values
for the average-annual values. Releases are compared within a scenario,
so every run of a scenario uses the same sources.
"""

import csv
import math
import os
import sys
from collections import defaultdict

# variable -> (aggregation over a year of daily values, unit)
#   "s" = sum (fluxes), "m" = mean (states)
WB = {
    "precip": ("s", "mm"), "snofall": ("s", "mm"), "snomlt": ("s", "mm"),
    "surq_gen": ("s", "mm"), "latq": ("s", "mm"), "qtile": ("s", "mm"),
    "perc": ("s", "mm"), "wateryld": ("s", "mm"), "et": ("s", "mm"),
    "eplant": ("s", "mm"), "esoil": ("s", "mm"), "pet": ("s", "mm"),
    "irr": ("s", "mm"), "sw_ave": ("m", "mm"), "cn": ("m", "-"),
}
PW = {
    "lai": ("m", "m2/m2"), "bioms": ("m", "kg/ha"), "yield": ("s", "kg/ha"),
    "residue": ("m", "kg/ha"), "strsw": ("s", "-"), "strsn": ("s", "-"),
    "strsp": ("s", "-"), "strstmp": ("s", "-"), "strsa": ("s", "-"),
}
NB = {
    "fertn": ("s", "kg/ha"), "fertp": ("s", "kg/ha"), "fixn": ("s", "kg/ha"),
    "denit": ("s", "kg/ha"), "nuptake": ("s", "kg/ha"),
    "puptake": ("s", "kg/ha"), "grzn": ("s", "kg/ha"),
}
LS_NUT = {
    "surqno3": ("s", "kg/ha"), "lat3no3": ("s", "kg/ha"),
    "tileno3": ("s", "kg/ha"), "surqsolp": ("s", "kg/ha"),
    "sedorgn": ("s", "kg/ha"), "sedorgp": ("s", "kg/ha"),
    "sedminp": ("s", "kg/ha"), "lchlabp": ("s", "kg/ha"),
}
LS_SED = {"sedyld": ("s", "t/ha")}


def num(tok):
    try:
        v = float(tok)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def read_table(path):
    """Read a SWAT+ text output: title, header, units, then data rows.

    Returns (header names, list of token lists)."""
    with open(path, errors="replace") as f:
        f.readline()                      # title
        names = f.readline().split()
        f.readline()                      # units
        rows = [line.split() for line in f if line.strip()]
    return names, rows


def hru_areas(run_dir):
    """HRU name -> area (ha) from hru.con."""
    path = os.path.join(run_dir, "hru.con")
    areas = {}
    if not os.path.exists(path):
        return areas
    with open(path, errors="replace") as f:
        f.readline()
        names = f.readline().split()
        try:
            i_name, i_area = names.index("name"), names.index("area")
        except ValueError:
            return areas
        for line in f:
            t = line.split()
            if len(t) > max(i_name, i_area):
                a = num(t[i_area])
                if a is not None:
                    areas[t[i_name]] = a
    return areas


def table_by_year(path, variables, areas, daily):
    """Return {var: {year: value}} from one output file.

    HRU rows are area-weighted; daily rows are aggregated per year."""
    names, rows = read_table(path)
    if "yr" not in names:
        return {}
    i_yr = names.index("yr")
    i_name = names.index("name") if "name" in names else None
    cols = {v: names.index(v) for v in variables if v in names}
    # (year, var) -> [weighted sum, weight]          for yearly rows
    # (year, var) -> daily values aggregated first per unit, then weighted
    acc = defaultdict(lambda: [0.0, 0.0])
    if daily:
        per_unit = defaultdict(lambda: [0.0, 0])   # (yr, unit, var) -> [sum, n]
    for t in rows:
        yr = num(t[i_yr]) if len(t) > i_yr else None
        if yr is None:
            continue
        yr = int(yr)
        unit = t[i_name] if i_name is not None and len(t) > i_name else "basin"
        w = areas.get(unit, 1.0) if unit != "basin" else 1.0
        for v, i in cols.items():
            if len(t) <= i:
                continue
            x = num(t[i])
            if x is None:
                continue
            if daily:
                p = per_unit[(yr, unit, v)]
                p[0] += x
                p[1] += 1
            else:
                a = acc[(yr, v)]
                a[0] += w * x
                a[1] += w
    if daily:
        for (yr, unit, v), (s, n) in per_unit.items():
            agg = s if variables[v][0] == "s" else s / n
            w = areas.get(unit, 1.0) if unit != "basin" else 1.0
            a = acc[(yr, v)]
            a[0] += w * agg
            a[1] += w
    out = defaultdict(dict)
    for (yr, v), (s, w) in acc.items():
        if w > 0:
            out[v][yr] = s / w
    return out


def table_aa(path, variables, areas):
    """Return {var: value} from an average-annual file (area-weighted)."""
    names, rows = read_table(path)
    i_name = names.index("name") if "name" in names else None
    cols = {v: names.index(v) for v in variables if v in names}
    acc = defaultdict(lambda: [0.0, 0.0])
    for t in rows:
        unit = t[i_name] if i_name is not None and len(t) > i_name else "basin"
        w = areas.get(unit, 1.0) if unit != "basin" else 1.0
        for v, i in cols.items():
            if len(t) > i:
                x = num(t[i])
                if x is not None:
                    acc[v][0] += w * x
                    acc[v][1] += w
    return {v: s / w for v, (s, w) in acc.items() if w > 0}


def family(run_dir, fam, variables, areas):
    """Yearly and average-annual values for an output family (wb, pw, ...)."""
    p = lambda name: os.path.join(run_dir, name)
    yearly, src_y = {}, None
    for name, daily in ((f"basin_{fam}_yr.txt", False),
                        (f"hru_{fam}_yr.txt", False),
                        (f"basin_{fam}_day.txt", True),
                        (f"hru_{fam}_day.txt", True)):
        if os.path.exists(p(name)):
            yearly = table_by_year(p(name), variables, areas, daily)
            src_y = name
            if yearly:
                break
    aa, src_aa = {}, None
    for name in (f"basin_{fam}_aa.txt", f"hru_{fam}_aa.txt"):
        if os.path.exists(p(name)):
            aa = table_aa(p(name), variables, areas)
            src_aa = name
            if aa:
                break
    if not aa and yearly:
        aa = {v: sum(ys.values()) / len(ys) for v, ys in yearly.items() if ys}
        src_aa = f"mean of {src_y}"
    return yearly, aa, src_y, src_aa


def crops(run_dir):
    """Basin crop yields (t/ha) per plant and year, from basin_crop_yld_yr."""
    path = os.path.join(run_dir, "basin_crop_yld_yr.txt")
    yearly = defaultdict(dict)
    if not os.path.exists(path):
        return yearly, {}
    with open(path, errors="replace") as f:
        f.readline()
        f.readline()
        for line in f:
            t = line.split()
            # year plant_no plant_name harv_area yld(t) yld(t/ha)
            if len(t) >= 6 and num(t[0]) is not None and num(t[-1]) is not None:
                yearly[f"{t[2]}_yield"][int(num(t[0]))] = num(t[-1])
    aa = {}
    for v, ys in yearly.items():
        harvested = [y for y in ys.values() if y > 0]
        aa[v] = sum(harvested) / len(harvested) if harvested else 0.0
    return yearly, aa


def carbon(run_dir):
    """Basin organic carbon pools (kg/ha): yearly means and change."""
    path = os.path.join(run_dir, "basin_carbon_all.txt")
    if not os.path.exists(path):
        return {}, {}
    # The file has a title/header/units block only when output headers are
    # switched on; otherwise it starts directly with data rows.
    names = ["org_soilc", "org_plc", "org_resc"]
    rows = []
    with open(path, errors="replace") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if num(t[0]) is None:
                if "org_soilc" in t:
                    names = [n for n in t if n not in ("jday", "yr")]
                continue
            rows.append(t)
    acc = defaultdict(lambda: [0.0, 0])
    first, last = {}, {}
    for t in rows:
        vals = [num(x) for x in t]
        vals = [x for x in vals if x is not None]   # drops the "basin" label
        if len(vals) < 2 + len(names):
            continue
        yr = int(vals[1])
        for k, v in enumerate(names):
            x = vals[2 + k]
            a = acc[(yr, v)]
            a[0] += x
            a[1] += 1
            first.setdefault(v, x)
            last[v] = x
    yearly = defaultdict(dict)
    for (yr, v), (s, n) in acc.items():
        yearly[v][yr] = s / n
    aa = {v: sum(ys.values()) / len(ys) for v, ys in yearly.items()}
    for v in names:
        if v in first:
            aa[f"{v}_change"] = last[v] - first[v]
    return yearly, aa


def main():
    run_dir, out_csv = sys.argv[1], sys.argv[2]
    areas = hru_areas(run_dir)
    rows, sources = [], {}

    def emit(category, variables, yearly, aa, unit_of):
        for v in sorted(set(yearly) | set(aa)):
            u = unit_of(v)
            for yr in sorted(yearly.get(v, {})):
                rows.append((category, v, u, yr, yearly[v][yr]))
            if v in aa:
                rows.append((category, v, u, "aa", aa[v]))

    for category, fam, variables in (("water_balance", "wb", WB),
                                     ("plants", "pw", PW),
                                     ("nutrients", "nb", NB)):
        y, aa, sy, sa = family(run_dir, fam, variables, areas)
        sources[category] = {"yearly": sy, "aa": sa}
        emit(category, variables, y, aa, lambda v, d=variables: d[v][1])
        if category == "water_balance" and aa.get("precip"):
            for ratio, var in (("et_ratio", "et"), ("wyld_ratio", "wateryld")):
                if var in aa:
                    rows.append((category, ratio, "-", "aa", aa[var] / aa["precip"]))

    y, aa, sy, sa = family(run_dir, "ls", {**LS_NUT, **LS_SED}, areas)
    sources["nutrients_losses"] = sources["sediment"] = {"yearly": sy, "aa": sa}
    pick = lambda d, keys: {k: v for k, v in d.items() if k in keys}
    emit("nutrients", LS_NUT, pick(y, LS_NUT), pick(aa, LS_NUT), lambda v: LS_NUT[v][1])
    emit("sediment", LS_SED, pick(y, LS_SED), pick(aa, LS_SED), lambda v: LS_SED[v][1])

    y, aa = crops(run_dir)
    sources["crops"] = {"yearly": "basin_crop_yld_yr.txt", "aa": "mean of harvested years"}
    emit("crops", None, y, aa, lambda v: "t/ha")

    y, aa = carbon(run_dir)
    sources["carbon"] = {"yearly": "basin_carbon_all.txt (daily, yearly mean)",
                         "aa": "mean of yearly values; *_change = last - first day"}
    emit("carbon", None, y, aa, lambda v: "kg/ha")

    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["category", "variable", "unit", "year", "value"])
        for r in rows:
            w.writerow(r[:4] + (f"{r[4]:.6g}",))
    print(f"{len(rows)} values written to {out_csv}")
    for k, v in sources.items():
        print(f"  {k:18s} yearly: {v['yearly']}  aa: {v['aa']}")


if __name__ == "__main__":
    main()
