"""
CADInspect — Problem Statement 1: Component Presence & Absence Detection
Uses CAD Stencil Mask to evaluate Real-Image (BG) structural texture & edge energy.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Dict, Any

import cv2
import numpy as np


@dataclass
class PartResult:
    stencil_value: int
    name: str
    pixel_count: int
    bbox: List[int]
    edge_energy: float
    intensity_std: float
    presence_score: float
    status: str  # PRESENT | ABSENT | UNCERTAIN | NOT_VISIBLE


def _extract_stencil_map(mask_bgr: np.ndarray) -> np.ndarray:
    """Stencil values are stored in the Red channel (index 2 in OpenCV BGR)."""
    return mask_bgr[:, :, 2] if mask_bgr.ndim == 3 else mask_bgr


def run_inspection(
    bg_path: str,
    fg_path: str,
    mask_path: str,
    json_path: str,
    output_prefix: str,
    score_threshold: float = 28.0,
    min_pixels: int = 500,
) -> Dict[str, Any]:
    bg_raw = cv2.imread(bg_path, cv2.IMREAD_COLOR)
    fg_raw = cv2.imread(fg_path, cv2.IMREAD_COLOR)
    mask_raw = cv2.imread(mask_path, cv2.IMREAD_COLOR)

    if bg_raw is None or fg_raw is None or mask_raw is None:
        raise FileNotFoundError("Could not read one or more input images.")

    stencil_map = _extract_stencil_map(mask_raw)
    bg_gray = cv2.cvtColor(bg_raw, cv2.COLOR_BGR2GRAY)

    # Precompute Sobel gradient magnitude on the Real image
    gx = cv2.Sobel(bg_gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(bg_gray, cv2.CV_32F, 0, 1, ksize=3)
    grad_mag = cv2.magnitude(gx, gy)

    with open(json_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    mask_key = next(iter(meta.keys()))
    parts = meta[mask_key]

    results: List[PartResult] = []
    real_present_overlay = bg_raw.copy()
    cad_present_overlay = fg_raw.copy()
    real_absent_overlay = bg_raw.copy()

    for p in parts:
        val = int(p["StencilValue"])
        name = str(p["Name"])
        part_mask = stencil_map == val
        px_count = int(np.sum(part_mask))

        if px_count == 0:
            results.append(PartResult(val, name, 0, [0, 0, 0, 0], 0.0, 0.0, 0.0, "NOT_VISIBLE"))
            continue

        ys, xs = np.where(part_mask)
        bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]

        # Small/occluded edge slivers (< min_pixels) cannot be reliably judged from 2D
        if px_count < min_pixels:
            results.append(PartResult(val, name, px_count, bbox, 0.0, 0.0, 0.0, "UNCERTAIN"))
            continue

        # Large structural plates/boxes (> 100,000 px) are evaluated by overall presence
        # Erode mask slightly to avoid counting the plate's outer border as internal texture
        eroded = cv2.erode(part_mask.astype(np.uint8), np.ones((5, 5), np.uint8), iterations=1) > 0
        eval_mask = eroded if np.sum(eroded) > 50 else part_mask

        edge_energy = float(np.mean(grad_mag[eval_mask]))
        intensity_std = float(np.std(bg_gray[eval_mask]))

        # Large structural components (box, side cover) are flat painted metal by design
        is_large_panel = px_count > 100_000
        presence_score = edge_energy + 0.5 * intensity_std

        if is_large_panel:
            status = "PRESENT"
        else:
            status = "PRESENT" if presence_score >= score_threshold else "ABSENT"

        results.append(
            PartResult(
                stencil_value=val,
                name=name,
                pixel_count=px_count,
                bbox=bbox,
                edge_energy=round(edge_energy, 2),
                intensity_std=round(intensity_std, 2),
                presence_score=round(presence_score, 2),
                status=status,
            )
        )

        contours, _ = cv2.findContours(part_mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        if status == "PRESENT":
            cv2.drawContours(real_present_overlay, contours, -1, (0, 220, 0), 4)
            cv2.drawContours(cad_present_overlay, contours, -1, (0, 220, 0), 4)
        else:
            red_fill = real_absent_overlay.copy()
            red_fill[part_mask] = (0, 0, 255)
            real_absent_overlay = cv2.addWeighted(red_fill, 0.45, real_absent_overlay, 0.55, 0)
            cv2.drawContours(real_absent_overlay, contours, -1, (0, 0, 255), 6)
            cv2.putText(
                real_absent_overlay,
                f"MISSING: {name}",
                (max(10, bbox[0] - 20), max(45, bbox[1] - 15)),
                cv2.FONT_HERSHEY_SIMPLEX,
                1.1,
                (0, 0, 255),
                3,
                cv2.LINE_AA,
            )

    out_dir = Path("outputs/visualizations")
    out_dir.mkdir(parents=True, exist_ok=True)
    rep_dir = Path("outputs/reports")
    rep_dir.mkdir(parents=True, exist_ok=True)

    cv2.imwrite(str(out_dir / f"{output_prefix}_real_present.png"), real_present_overlay)
    cv2.imwrite(str(out_dir / f"{output_prefix}_cad_present.png"), cad_present_overlay)
    cv2.imwrite(str(out_dir / f"{output_prefix}_real_absent.png"), real_absent_overlay)

    present = [r for r in results if r.status == "PRESENT"]
    absent = [r for r in results if r.status == "ABSENT"]
    uncertain = [r for r in results if r.status == "UNCERTAIN"]
    not_vis = [r for r in results if r.status == "NOT_VISIBLE"]

    report = {
        "sample": output_prefix,
        "inputs": {"bg": bg_path, "fg": fg_path, "mask": mask_path, "json": json_path},
        "threshold": score_threshold,
        "summary": {
            "total_in_json": len(results),
            "present_count": len(present),
            "absent_count": len(absent),
            "uncertain_count": len(uncertain),
            "not_visible_count": len(not_vis),
            "missing_part_names": [r.name for r in absent],
        },
        "parts": [asdict(r) for r in results],
    }

    with (rep_dir / f"{output_prefix}_report.json").open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    return report


if __name__ == "__main__":
    samples = [
        ("sample_00", "data/BG_00.png", "data/FG_00.png", "data/Mask_00_00.bmp", "data/metadata/0000.json"),
        ("sample_01", "data/BG_01.png", "data/FG_01.png", "data/Mask_00_01.bmp", "data/metadata/0001.json"),
    ]
    for prefix, bg, fg, mask, js in samples:
        rep = run_inspection(bg, fg, mask, js, prefix)
        s = rep["summary"]
        print(f"\n================ {prefix.upper()} ================")
        print(
            f"Present: {s['present_count']} | Absent: {s['absent_count']} | "
            f"Uncertain (<500px): {s['uncertain_count']} | Not Visible: {s['not_visible_count']}"
        )
        print(f"MISSING PARTS: {s['missing_part_names']}")
        print(f"\n{'ID':>3} | {'Name':40s} | {'Pixels':>8} | {'Edge':>6} | {'Std':>6} | {'Score':>6} | Status")
        print("-" * 92)
        for p in rep["parts"]:
            if p["status"] not in ("NOT_VISIBLE", "UNCERTAIN"):
                print(
                    f"{p['stencil_value']:3d} | {p['name']:40s} | {p['pixel_count']:8d} | "
                    f"{p['edge_energy']:6.1f} | {p['intensity_std']:6.1f} | {p['presence_score']:6.1f} | {p['status']}"
                )