"""
CADInspect — Problem Statement 1: Bidirectional Component Presence & Absence Detection
1. CAD -> Real: Uses CAD Stencil Mask + JSON metadata to classify each expected part as
   PRESENT, ABSENT, UNCERTAIN (<500 px), or NOT_VISIBLE (0 px).
2. Real -> CAD: Scans flat structural CAD surfaces (excluding modeled fasteners and edges)
   for unmodeled physical features present in BG but absent in FG (EXTRA_IN_REAL).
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
    bbox: List[int]  # [x1, y1, x2, y2]
    edge_energy: float
    intensity_std: float
    presence_score: float
    status: str  # PRESENT | ABSENT | UNCERTAIN | NOT_VISIBLE


@dataclass
class ExtraRegionResult:
    region_id: str
    bbox: List[int]  # [x1, y1, x2, y2]
    area_px: int
    mean_bg_edge: float
    mean_fg_edge: float
    status: str = "EXTRA_IN_REAL"
    note: str = "Unmodeled physical feature detected in Real image with no corresponding CAD part"


def _extract_stencil_map(mask_bgr: np.ndarray) -> np.ndarray:
    """Stencil values are stored in the Red channel (index 2 in OpenCV BGR)."""
    return mask_bgr[:, :, 2] if mask_bgr.ndim == 3 else mask_bgr


def _detect_extra_in_real(
    bg_gray: np.ndarray,
    fg_gray: np.ndarray,
    stencil_map: np.ndarray,
    large_panel_stencils: List[int],
    min_area: int = 1000,
    max_area: int = 40000,
) -> List[ExtraRegionResult]:
    """
    Detect physical features visible in BG on flat structural panels where FG is smooth/empty,
    while ignoring outer-rim wear/tear and internal CAD seams.
    """
    if not large_panel_stencils:
        return []

    # 1. Build mask of large structural panels and erode inward by 90px to ignore outer-rim wear/chipped paint
    panel_mask = np.isin(stencil_map, large_panel_stencils).astype(np.uint8)
    erode_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (91, 91))
    safe_panel = cv2.erode(panel_mask, erode_kernel, iterations=1)

    # 2. Exclude all modeled non-panel parts (bolts, nuts, washers, plates) with a safety margin
    small_parts_mask = ((stencil_map > 0) & (~np.isin(stencil_map, large_panel_stencils))).astype(np.uint8)
    dilate_parts = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (35, 35))
    excluded_parts = cv2.dilate(small_parts_mask, dilate_parts, iterations=1)

    # 3. Compute blurred gradient magnitudes for both Real (BG) and CAD (FG)
    def _grad_mag(img: np.ndarray) -> np.ndarray:
        gx = cv2.Sobel(img, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(img, cv2.CV_32F, 0, 1, ksize=3)
        return cv2.GaussianBlur(cv2.magnitude(gx, gy), (9, 9), 0)

    bg_grad = _grad_mag(bg_gray)
    fg_grad = _grad_mag(fg_gray)

    # 4. Exclude internal CAD seams/rims (e.g., top lip of the box) so rim glare is never flagged
    cad_seams = (fg_grad > 18.0).astype(np.uint8)
    dilate_seams = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (35, 35))
    excluded_seams = cv2.dilate(cad_seams, dilate_seams, iterations=1)

    search_mask = (safe_panel > 0) & (excluded_parts == 0) & (excluded_seams == 0)
    if np.sum(search_mask) == 0:
        return []

    # 5. An unmodeled part has strong real-image edges where the CAD surface is completely flat
    diff_map = np.zeros_like(bg_grad, dtype=np.uint8)
    anomaly = search_mask & (bg_grad > 40.0) & (fg_grad < 12.0) & ((bg_grad - fg_grad) > 30.0)
    diff_map[anomaly] = 255

    close_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))
    blobs = cv2.morphologyEx(diff_map, cv2.MORPH_CLOSE, close_kernel)
    open_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    blobs = cv2.morphologyEx(blobs, cv2.MORPH_OPEN, open_kernel)

    contours, _ = cv2.findContours(blobs, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    extras: List[ExtraRegionResult] = []

    idx = 1
    for cnt in contours:
        area = int(cv2.contourArea(cnt))
        if area < min_area or area > max_area:
            continue

        x, y, w, h = cv2.boundingRect(cnt)
        aspect = max(w, h) / max(1, min(w, h))
        if aspect > 4.0:
            continue

        blob_mask = np.zeros_like(diff_map, dtype=np.uint8)
        cv2.drawContours(blob_mask, [cnt], -1, 255, thickness=cv2.FILLED)
        m_bool = blob_mask > 0

        extras.append(
            ExtraRegionResult(
                region_id=f"EXTRA_{idx:02d}",
                bbox=[int(x), int(y), int(x + w), int(y + h)],
                area_px=area,
                mean_bg_edge=round(float(np.mean(bg_grad[m_bool])), 2),
                mean_fg_edge=round(float(np.mean(fg_grad[m_bool])), 2),
            )
        )
        idx += 1

    return extras


def run_inspection(
    bg_path: str,
    fg_path: str,
    mask_path: str,
    json_path: str,
    output_prefix: str,
    score_threshold: float = 25.5,
    min_pixels: int = 500,
) -> Dict[str, Any]:
    bg_raw = cv2.imread(bg_path, cv2.IMREAD_COLOR)
    fg_raw = cv2.imread(fg_path, cv2.IMREAD_COLOR)
    mask_raw = cv2.imread(mask_path, cv2.IMREAD_COLOR)

    if bg_raw is None or fg_raw is None or mask_raw is None:
        raise FileNotFoundError("Could not read one or more input images.")

    stencil_map = _extract_stencil_map(mask_raw)
    bg_gray = cv2.cvtColor(bg_raw, cv2.COLOR_BGR2GRAY)
    fg_gray = cv2.cvtColor(fg_raw, cv2.COLOR_BGR2GRAY)

    # Precompute Sobel gradient magnitude on the Real image
    gx = cv2.Sobel(bg_gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(bg_gray, cv2.CV_32F, 0, 1, ksize=3)
    grad_mag = cv2.magnitude(gx, gy)

    with open(json_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    mask_key = next(iter(meta.keys()))
    parts = meta[mask_key]

    results: List[PartResult] = []
    large_panel_stencils: List[int] = []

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

        # Erode mask slightly to avoid counting outer borders as internal texture
        eroded = cv2.erode(part_mask.astype(np.uint8), np.ones((5, 5), np.uint8), iterations=1) > 0
        eval_mask = eroded if np.sum(eroded) > 50 else part_mask

        edge_energy = float(np.mean(grad_mag[eval_mask]))
        intensity_std = float(np.std(bg_gray[eval_mask]))
        presence_score = edge_energy + 0.5 * intensity_std

        # Large structural components (box, side cover) are flat painted metal by design
        is_large_panel = px_count > 100_000
        if is_large_panel:
            large_panel_stencils.append(val)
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

    # Bidirectional check: Real -> CAD (unmodeled features in Real image)
    extra_regions = _detect_extra_in_real(bg_gray, fg_gray, stencil_map, large_panel_stencils)
    for ex in extra_regions:
        x1, y1, x2, y2 = ex.bbox
        # Highlight in Yellow/Cyan (BGR: 0, 255, 255) on the discrepancy overlay
        cv2.rectangle(real_absent_overlay, (x1, y1), (x2, y2), (0, 255, 255), 5)
        cv2.putText(
            real_absent_overlay,
            f"EXTRA IN REAL: {ex.region_id}",
            (max(10, x1 - 10), max(45, y1 - 15)),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.0,
            (0, 255, 255),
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

    overall_status = "PASS" if (len(absent) == 0 and len(extra_regions) == 0) else "FAIL"

    report = {
        "sample": output_prefix,
        "overall_status": overall_status,
        "inputs": {"bg": bg_path, "fg": fg_path, "mask": mask_path, "json": json_path},
        "outputs": {
            "real_present": f"outputs/visualizations/{output_prefix}_real_present.png",
            "cad_present": f"outputs/visualizations/{output_prefix}_cad_present.png",
            "real_absent": f"outputs/visualizations/{output_prefix}_real_absent.png",
        },
        "threshold": score_threshold,
        "summary": {
            "total_in_json": len(results),
            "present_count": len(present),
            "absent_count": len(absent),
            "uncertain_count": len(uncertain),
            "not_visible_count": len(not_vis),
            "extra_in_real_count": len(extra_regions),
            "missing_part_names": [r.name for r in absent],
        },
        "parts": [asdict(r) for r in results],
        "extra_in_real": [asdict(e) for e in extra_regions],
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
        print(f"\n================ {prefix.upper()} ({rep['overall_status']}) ================")
        print(
            f"Present: {s['present_count']} | Absent: {s['absent_count']} | "
            f"Uncertain (<500px): {s['uncertain_count']} | Not Visible: {s['not_visible_count']} | "
            f"Extra in Real: {s['extra_in_real_count']}"
        )
        print(f"MISSING PARTS: {s['missing_part_names']}")
        if rep["extra_in_real"]:
            for ex in rep["extra_in_real"]:
                print(
                    f"  [EXTRA] {ex['region_id']} | bbox={ex['bbox']} | area={ex['area_px']} px | "
                    f"BG_edge={ex['mean_bg_edge']} vs FG_edge={ex['mean_fg_edge']}"
                )
        print(f"\n{'ID':>3} | {'Name':40s} | {'Pixels':>8} | {'Edge':>6} | {'Std':>6} | {'Score':>6} | Status")
        print("-" * 92)
        for p in rep["parts"]:
            if p["status"] not in ("NOT_VISIBLE", "UNCERTAIN"):
                print(
                    f"{p['stencil_value']:3d} | {p['name']:40s} | {p['pixel_count']:8d} | "
                    f"{p['edge_energy']:6.1f} | {p['intensity_std']:6.1f} | {p['presence_score']:6.1f} | {p['status']}"
                )
