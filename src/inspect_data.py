import json
from pathlib import Path
import cv2
import numpy as np


def inspect_sample(bg_path: str, fg_path: str, mask_path: str, json_path: str):
    print(f"\n==================== {Path(json_path).name} ====================")
    bg = cv2.imread(bg_path, cv2.IMREAD_UNCHANGED)
    fg = cv2.imread(fg_path, cv2.IMREAD_UNCHANGED)
    mask = cv2.imread(mask_path, cv2.IMREAD_UNCHANGED)

    print(f"BG   shape: {bg.shape}, dtype: {bg.dtype}")
    print(f"FG   shape: {fg.shape}, dtype: {fg.dtype}")
    print(f"Mask shape: {mask.shape}, dtype: {mask.dtype}")

    # Extract 2D mask array (handle grayscale or 3-channel BMP)
    mask_2d = mask[:, :, 0] if mask.ndim == 3 else mask
    unique_vals = np.unique(mask_2d)
    print(f"Unique pixel values in Mask ({len(unique_vals)}): {unique_vals[:25]}")

    with open(json_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    mask_key = next(iter(meta.keys()))
    parts = meta[mask_key]
    print(f"Total parts in JSON ({mask_key}): {len(parts)}")

    zero_pixel_parts = []
    for p in parts:
        val = p["StencilValue"]
        px_count = int(np.sum(mask_2d == val))
        if px_count == 0:
            zero_pixel_parts.append(p["Name"])
        print(f"  Stencil {val:2d} | {p['Name']:20s} | {px_count:8d} px")

    if zero_pixel_parts:
        print(f"WARNING - Parts with 0 pixels in mask: {zero_pixel_parts}")


if __name__ == "__main__":
    inspect_sample(
        "data/BG_00.png",
        "data/FG_00.png",
        "data/Mask_00_00.bmp",
        "data/metadata/0000.json",
    )
    inspect_sample(
        "data/BG_01.png",
        "data/FG_01.png",
        "data/Mask_00_01.bmp",
        "data/metadata/0001.json",
    )