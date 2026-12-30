"""Recompute descriptive multimeter repeatability statistics from author-transcribed readings."""
from pathlib import Path
import csv
import statistics
root = Path(__file__).resolve().parent
with (root / "data/repeatability-raw.csv").open(newline="") as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 5
means = {}
with (root / "results/repeatability-summary.csv").open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["condition", "mode", "n", "mean_mV", "sample_sd_mV", "min_mV", "max_mV", "cv_pct"])
    for condition in ("off", "idle", "load"):
        for mode in ("dc", "ac"):
            vals = [float(r[f"{condition}_{mode}_mV"]) for r in rows]
            mean, sd = statistics.mean(vals), statistics.stdev(vals)
            w.writerow([condition, mode.upper(), len(vals), f"{mean:.2f}", f"{sd:.6f}", min(vals),max(vals),f"{100*sd/mean:.6f}"])
            if mode == "ac":
                means[condition] = mean
with (root / "results/ac-comparisons.csv").open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["from_state", "to_state", "mean_difference_mV", "relative_change_pct"])
    for a,b in (("off","idle"),("off","load"),("idle","load")):
        d=means[b]-means[a]
        w.writerow([a,b,f"{d:.2f}",f"{100*d/means[a]:.2f}"])
