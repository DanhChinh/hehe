"""Shared feature extraction for live 30-step progress streams and historical backtests."""

import json
import math
import numpy as np


def round_second_significant_digit(n):
    """Round a number to its second most significant decimal digit."""
    if n == 0:
        return 0
    order = int(math.log10(abs(n)))
    if order == 0:
        return round(n)
    base = 10 ** (order - 1)
    return round(n / base) * base


def mean_rounded_second_digit(values):
    """Compute arithmetic mean rounded to second most significant digit."""
    if not values:
        return 0
    return round_second_significant_digit(sum(values) / len(values))


def parse_progress(value, max_steps=30):
    """Parse raw progress JSON/list into per-step dictionaries capped at `max_steps`."""
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, list):
        return []

    if max_steps is not None and max_steps > 0:
        value = value[:max_steps]

    snapshots = []
    for snapshot in value:
        row = {}
        if isinstance(snapshot, list):
            for idx, entity in enumerate(snapshot):
                if not isinstance(entity, dict):
                    continue
                # Fallback to positional eid (2 then 1) if eid is missing in legacy payloads.
                eid = str(entity.get("eid", 2 if idx == 0 else 1))
                row[f"bc_{eid}"] = float(entity.get("bc", 0))
                row[f"v_{eid}"] = float(entity.get("v", 0))
        if row:
            snapshots.append(row)
    return snapshots


def extract_basic_features(progress, is_end=False):
    """Extract legacy 2D ratio features [feat_0, feat_1] from steps 25:29."""
    if isinstance(progress, str):
        try:
            progress_arr = json.loads(progress)
        except json.JSONDecodeError:
            return None
    elif isinstance(progress, list):
        progress_arr = progress
    else:
        return None

    if is_end and (len(progress_arr) < 49 or len(progress_arr) > 63):
        return None
    if len(progress_arr) < 29:
        return None

    sublist = progress_arr[25:29]
    bc2, v2, bc1, v1 = [], [], [], []
    for pair in sublist:
        if not isinstance(pair, list) or len(pair) < 2:
            return None
        bc2.append(pair[0]["bc"])
        bc1.append(pair[1]["bc"])
        v2.append(pair[0]["v"])
        v1.append(pair[1]["v"])

    bc2_m = mean_rounded_second_digit(bc2)
    bc1_m = mean_rounded_second_digit(bc1)
    v2_m = mean_rounded_second_digit(v2) // 1_000_000
    v1_m = mean_rounded_second_digit(v1) // 1_000_000

    if bc1_m and bc2_m and v1_m and v2_m:
        return [round(bc1_m / (bc1_m + bc2_m), 2), round(v1_m / (v1_m + v2_m), 2)]
    return None


def extract_progress_features(value, max_steps=30):
    """Extract causal time-series features from the first `max_steps` progress snapshots."""
    snapshots = parse_progress(value, max_steps=max_steps)
    if not snapshots:
        return None

    names = sorted({key for snapshot in snapshots for key in snapshot})
    arrays = {
        name: np.array([snapshot.get(name, 0.0) for snapshot in snapshots], dtype=float)
        for name in names
    }

    features = {"progress_length": float(len(snapshots))}
    x = np.arange(len(snapshots), dtype=float)

    for name, values in arrays.items():
        features[f"{name}_first"] = float(values[0])
        features[f"{name}_last"] = float(values[-1])
        features[f"{name}_max"] = float(values.max())
        features[f"{name}_mean"] = float(values.mean())
        features[f"{name}_std"] = float(values.std())
        features[f"{name}_median"] = float(np.median(values))
        features[f"{name}_change"] = float(values[-1] - values[0])
        features[f"{name}_slope"] = float(np.polyfit(x, values, 1)[0]) if len(values) >= 2 else 0.0

        differences = np.diff(values)
        features[f"{name}_diff_mean"] = float(differences.mean()) if len(differences) else 0.0
        features[f"{name}_diff_max"] = float(differences.max()) if len(differences) else 0.0
        features[f"{name}_positive_steps"] = float(np.mean(differences > 0)) if len(differences) else 0.0

        # Acceleration in the final 5 steps relative to the overall pace.
        tail_diffs = differences[-5:] if len(differences) >= 5 else differences
        features[f"{name}_tail5_diff_mean"] = float(tail_diffs.mean()) if len(tail_diffs) else 0.0

        for segment in (5, 10, 15):
            features[f"{name}_first_{segment}"] = float(np.mean(values[:segment]))
            features[f"{name}_last_{segment}"] = float(np.mean(values[-segment:]))

        grid = np.linspace(0, len(values) - 1, 12)
        sampled = np.interp(grid, np.arange(len(values)), values)
        for idx, sample_val in enumerate(sampled):
            features[f"{name}_shape_{idx:02d}"] = float(sample_val)

    bc_1 = arrays.get("bc_1")
    bc_2 = arrays.get("bc_2")
    v_1 = arrays.get("v_1")
    v_2 = arrays.get("v_2")

    if bc_1 is not None and bc_2 is not None:
        bc_sum = bc_1[-1] + bc_2[-1]
        features["bc_final_ratio_1"] = float(bc_1[-1] / bc_sum) if bc_sum else 0.5
        features["bc_final_diff"] = float(bc_1[-1] - bc_2[-1])
        bc_sum_series = bc_1 + bc_2
        bc_ratio_series = np.where(bc_sum_series > 0, bc_1 / bc_sum_series, 0.5)
        features["bc_ratio_change"] = float(bc_ratio_series[-1] - bc_ratio_series[0])
        features["bc_ratio_tail5_mean"] = float(np.mean(bc_ratio_series[-5:]))

    if v_1 is not None and v_2 is not None:
        v_sum = v_1[-1] + v_2[-1]
        features["v_final_ratio_1"] = float(v_1[-1] / v_sum) if v_sum else 0.5
        features["v_final_diff"] = float(v_1[-1] - v_2[-1])
        v_sum_series = v_1 + v_2
        v_ratio_series = np.where(v_sum_series > 0, v_1 / v_sum_series, 0.5)
        features["v_ratio_change"] = float(v_ratio_series[-1] - v_ratio_series[0])
        features["v_ratio_tail5_mean"] = float(np.mean(v_ratio_series[-5:]))

    return features
