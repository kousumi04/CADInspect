"""
Milestone 1: Input Validation and 3D Data Assessment
Validates CAD models, 3D point clouds, component metadata, and optional tolerances.
Explicitly identifies missing 3D blockers before inspection begins.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional


CAD_EXTENSIONS = {".step", ".stp", ".iges", ".igs", ".stl", ".obj"}
PRIMARY_CAD_EXTENSIONS = {".step", ".stp", ".iges", ".igs"}
POINTCLOUD_EXTENSIONS = {".ply", ".pcd", ".xyz", ".pts"}
IMAGE_2D_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
METADATA_EXTENSIONS = {".json"}


@dataclass
class FileEntry:
    filename: str
    path: str
    extension: str
    size_bytes: int
    category: str
    is_valid: bool
    notes: str = ""


@dataclass
class ValidationReport:
    timestamp_utc: str
    data_directory: str
    ready_for_3d_inspection: bool
    has_primary_cad: bool
    has_fallback_mesh: bool
    has_point_cloud: bool
    has_metadata_json: bool
    has_tolerances: bool
    has_calibration: bool
    has_2d_reference_only: bool
    files: List[FileEntry] = field(default_factory=list)
    blockers: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)


def _validate_json_file(file_path: Path) -> tuple[bool, str, str]:
    """Check if a JSON file is valid and classify its role."""
    try:
        with file_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        return False, "metadata_invalid", f"Invalid JSON: {exc}"

    name_lower = file_path.name.lower()
    if "tolerance" in name_lower:
        return True, "tolerances", "Valid JSON tolerance configuration"
    if "calib" in name_lower:
        return True, "calibration", "Valid JSON calibration file"
    if isinstance(data, dict) and ("components" in data or len(data) > 0):
        return True, "metadata", f"Valid JSON with {len(data)} top-level keys"
    return True, "metadata", "Valid JSON file"


def validate_directory(data_dir: str | Path) -> ValidationReport:
    """Scan a data directory and assess readiness for 3D CAD-to-Real inspection."""
    root = Path(data_dir).resolve()
    files: List[FileEntry] = []
    blockers: List[str] = []
    warnings: List[str] = []
    recommendations: List[str] = []

    if not root.exists():
        blockers.append(f"Data directory does not exist: {root}")
        return ValidationReport(
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            data_directory=str(root),
            ready_for_3d_inspection=False,
            has_primary_cad=False,
            has_fallback_mesh=False,
            has_point_cloud=False,
            has_metadata_json=False,
            has_tolerances=False,
            has_calibration=False,
            has_2d_reference_only=False,
            blockers=blockers,
        )

    has_primary_cad = False
    has_fallback_mesh = False
    has_point_cloud = False
    has_metadata_json = False
    has_tolerances = False
    has_calibration = False
    has_2d_images = False

    for item in sorted(root.rglob("*")):
        if not item.is_file():
            continue

        ext = item.suffix.lower()
        size = item.stat().st_size

        if size == 0:
            files.append(FileEntry(item.name, str(item), ext, size, "empty", False, "File is empty (0 bytes)"))
            warnings.append(f"Empty file detected: {item.name}")
            continue

        if ext in PRIMARY_CAD_EXTENSIONS:
            has_primary_cad = True
            files.append(FileEntry(item.name, str(item), ext, size, "cad_brep", True, "Primary B-Rep CAD model"))
        elif ext in CAD_EXTENSIONS:
            has_fallback_mesh = True
            files.append(FileEntry(item.name, str(item), ext, size, "cad_mesh", True, "Mesh CAD (no B-Rep hierarchy)"))
        elif ext in POINTCLOUD_EXTENSIONS:
            has_point_cloud = True
            files.append(FileEntry(item.name, str(item), ext, size, "point_cloud", True, "3D point cloud scan"))
        elif ext in METADATA_EXTENSIONS:
            is_valid, category, note = _validate_json_file(item)
            files.append(FileEntry(item.name, str(item), ext, size, category, is_valid, note))
            if is_valid:
                if category == "tolerances":
                    has_tolerances = True
                elif category == "calibration":
                    has_calibration = True
                else:
                    has_metadata_json = True
            else:
                blockers.append(f"Corrupted JSON file: {item.name}")
        elif ext in IMAGE_2D_EXTENSIONS:
            has_2d_images = True
            files.append(FileEntry(item.name, str(item), ext, size, "image_2d_reference", True, "2D reference image only"))
        else:
            files.append(FileEntry(item.name, str(item), ext, size, "unknown", False, f"Unsupported extension: {ext}"))

    # Evaluate blockers
    if not has_primary_cad and not has_fallback_mesh:
        blockers.append("BLOCKER: Missing 3D CAD model (.step/.stp/.iges preferred).")
        recommendations.append(
            "Download a multi-component mechanical STEP assembly (e.g., bolted flange/bracket) from GrabCAD and place it in data/cad/."
        )
    elif not has_primary_cad and has_fallback_mesh:
        warnings.append(
            "Only mesh CAD (.stl/.obj) found. Assembly hierarchy and component names must be supplied via JSON metadata."
        )

    if not has_point_cloud:
        blockers.append("BLOCKER: Missing 3D point cloud scan (.ply/.pcd/.xyz).")
        recommendations.append(
            "Place a real 3D scan in data/scans/, or generate a clearly labeled synthetic point cloud from the CAD model for controlled testing."
        )

    if not has_metadata_json:
        warnings.append("No component metadata JSON found. Component IDs/names will rely solely on STEP assembly tree.")

    if not has_tolerances:
        warnings.append(
            "No engineering tolerance JSON found. Dimensional PASS/FAIL cannot be evaluated until tolerances are supplied (never invent tolerances)."
        )

    has_2d_reference_only = has_2d_images and not (has_primary_cad or has_fallback_mesh or has_point_cloud)
    if has_2d_reference_only:
        blockers.append(
            "BLOCKER: Only 2D RGB/mask images detected. Accurate 3D dimensional verification cannot be performed from single 2D photographs."
        )

    ready = (has_primary_cad or has_fallback_mesh) and has_point_cloud and len(blockers) == 0

    return ValidationReport(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        data_directory=str(root),
        ready_for_3d_inspection=ready,
        has_primary_cad=has_primary_cad,
        has_fallback_mesh=has_fallback_mesh,
        has_point_cloud=has_point_cloud,
        has_metadata_json=has_metadata_json,
        has_tolerances=has_tolerances,
        has_calibration=has_calibration,
        has_2d_reference_only=has_2d_reference_only,
        files=files,
        blockers=blockers,
        warnings=warnings,
        recommendations=recommendations,
    )


def save_report(report: ValidationReport, output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        json.dump(asdict(report), f, indent=2)
    return out


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="CADInspect Milestone 1: Input Validator")
    parser.add_argument("--data-dir", default="data", help="Path to directory containing CAD, scans, and metadata")
    parser.add_argument("--out", default="outputs/reports/input_validation_report.json", help="Output JSON report path")
    args = parser.parse_args()

    result = validate_directory(args.data_dir)
    saved_path = save_report(result, args.out)

    print(f"\n=== CADInspect Input Validation Report ===")
    print(f"Directory: {result.data_directory}")
    print(f"Ready for 3D Inspection: {'YES' if result.ready_for_3d_inspection else 'NO'}")
    print(f"Files Found: {len(result.files)}")
    for entry in result.files:
        print(f"  - [{entry.category}] {entry.filename} ({entry.size_bytes} bytes) -> {entry.notes}")

    if result.blockers:
        print("\nBLOCKERS:")
        for b in result.blockers:
            print(f"  [X] {b}")

    if result.warnings:
        print("\nWARNINGS:")
        for w in result.warnings:
            print(f"  [!] {w}")

    if result.recommendations:
        print("\nRECOMMENDATIONS:")
        for r in result.recommendations:
            print(f"  -> {r}")

    print(f"\nSaved JSON report to: {saved_path}\n")