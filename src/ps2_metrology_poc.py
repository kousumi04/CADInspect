"""
CADInspect — Problem Statement 2 Proof-of-Concept (3D Metrology)
Demonstrates datum-locked CAD-to-scan alignment (FPFH + RANSAC + Point-to-Plane ICP)
and per-component 3D position & dimension deviation checks.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import open3d as o3d
import trimesh


def _synthetic_assembly_parts() -> Dict[str, trimesh.Trimesh]:
    """Fallback multi-part assembly (in mm) if no mesh file is passed."""
    housing = trimesh.creation.box(extents=[120.0, 120.0, 200.0])
    flange = trimesh.creation.cylinder(radius=45.0, height=12.0, sections=32)
    flange.apply_translation([0.0, 0.0, 106.0])

    bolt_a = trimesh.creation.cylinder(radius=6.0, height=20.0, sections=16)
    bolt_a.apply_translation([30.0, 0.0, 114.0])

    bolt_b = trimesh.creation.cylinder(radius=6.0, height=20.0, sections=16)
    bolt_b.apply_translation([-30.0, 0.0, 114.0])

    return {
        "Main_Housing_Datum": housing,
        "Top_Flange": flange,
        "Bolt_Right": bolt_a,
        "Bolt_Left": bolt_b,
    }


def load_parts(mesh_path: Path | None) -> Dict[str, trimesh.Trimesh]:
    if mesh_path is None or not mesh_path.exists():
        return _synthetic_assembly_parts()

    loaded = trimesh.load(str(mesh_path), force="scene")
    parts: Dict[str, trimesh.Trimesh] = {}

    if isinstance(loaded, trimesh.Scene):
        idx = 1
        for name, geom in loaded.geometry.items():
            if isinstance(geom, trimesh.Trimesh) and len(geom.vertices) > 0:
                clean = name.strip() if name and not name.startswith("\\U+") else f"Part_{idx:02d}"
                if clean in parts:
                    clean = f"{clean}_{idx}"
                parts[clean] = geom.copy()
                idx += 1

    if not parts:
        return _synthetic_assembly_parts()

    # Normalize largest dimension to 200 mm so tolerances are in clean engineering units (mm)
    all_extents = np.vstack([m.extents for m in parts.values()])
    max_span = float(np.max(all_extents))
    if max_span > 0:
        scale = 200.0 / max_span
        for m in parts.values():
            m.apply_scale(scale)

    return parts


def to_o3d_pcd(mesh: trimesh.Trimesh, n_points: int = 2500, voxel_size: float = 2.0) -> o3d.geometry.PointCloud:
    pts, _ = trimesh.sample.sample_surface(mesh, n_points)
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(pts)
    pcd = pcd.voxel_down_sample(voxel_size=voxel_size)
    pcd.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=voxel_size * 3.0, max_nn=30))
    return pcd


def register_datum(
    nominal_datum: o3d.geometry.PointCloud,
    scan_datum: o3d.geometry.PointCloud,
    voxel_size: float = 2.0,
) -> np.ndarray:
    """Global RANSAC + Point-to-Plane ICP alignment locked to the primary datum part."""
    nom_down = nominal_datum.voxel_down_sample(voxel_size)
    scan_down = scan_datum.voxel_down_sample(voxel_size)
    nom_down.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=voxel_size * 2.5, max_nn=30))
    scan_down.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=voxel_size * 2.5, max_nn=30))

    fpfh_nom = o3d.pipelines.registration.compute_fpfh_feature(
        nom_down, o3d.geometry.KDTreeSearchParamHybrid(radius=voxel_size * 5.0, max_nn=100)
    )
    fpfh_scan = o3d.pipelines.registration.compute_fpfh_feature(
        scan_down, o3d.geometry.KDTreeSearchParamHybrid(radius=voxel_size * 5.0, max_nn=100)
    )

    ransac = o3d.pipelines.registration.registration_ransac_based_on_feature_matching(
        scan_down,
        nom_down,
        fpfh_scan,
        fpfh_nom,
        mutual_filter=True,
        max_correspondence_distance=voxel_size * 2.0,
        estimation_method=o3d.pipelines.registration.TransformationEstimationPointToPoint(False),
        ransac_n=3,
        criteria=o3d.pipelines.registration.RANSACConvergenceCriteria(40000, 0.999),
    )

    icp = o3d.pipelines.registration.registration_icp(
        scan_datum,
        nominal_datum,
        max_correspondence_distance=voxel_size * 1.5,
        init=ransac.transformation,
        estimation_method=o3d.pipelines.registration.TransformationEstimationPointToPlane(),
    )
    return icp.transformation


def rotation_angle_deg(T: np.ndarray) -> float:
    R = T[:3, :3]
    val = np.clip((np.trace(R) - 1.0) / 2.0, -1.0, 1.0)
    return float(np.degrees(np.arccos(val)))


def run_metrology_poc(
    mesh_path: Path | None = None,
    pos_tol_mm: float = 2.0,
    dim_tol_mm: float = 2.0,
) -> Dict:
    parts = load_parts(mesh_path)
    # Largest part by bounding-box volume serves as the fixed datum
    sorted_names = sorted(parts.keys(), key=lambda k: float(np.prod(parts[k].extents)), reverse=True)
    datum_name = sorted_names[0]
    target_names = sorted_names[1:3] if len(sorted_names) > 1 else sorted_names

    nominal_pcds: Dict[str, o3d.geometry.PointCloud] = {
        name: to_o3d_pcd(mesh, n_points=3000, voxel_size=1.5) for name, mesh in parts.items()
    }

    # Build a simulated 3D scan with sensor noise + injected defects on target parts
    rng = np.random.default_rng(42)
    scan_pcds: Dict[str, o3d.geometry.PointCloud] = {}
    injected_defects: Dict[str, str] = {}

    # Apply a known global scan pose offset (e.g., 25 mm translation + 12 deg rotation)
    global_pose = np.eye(4)
    theta = np.radians(12.0)
    global_pose[:3, :3] = np.array([
        [np.cos(theta), -np.sin(theta), 0.0],
        [np.sin(theta),  np.cos(theta), 0.0],
        [0.0,            0.0,           1.0],
    ])
    global_pose[:3, 3] = [25.0, -15.0, 10.0]

    for idx, (name, nom_pcd) in enumerate(nominal_pcds.items()):
        pts = np.asarray(nom_pcd.points).copy()
        center = pts.mean(axis=0)

        if name == target_names[0]:
            # Defect 1: +4.5 mm shift along X
            pts = pts + np.array([4.5, 0.0, 0.0])
            injected_defects[name] = "Injected +4.5 mm X-axis position shift"
        elif len(target_names) > 1 and name == target_names[1]:
            # Defect 2: +8% dimension scale around part centroid
            pts = center + (pts - center) * 1.08
            injected_defects[name] = "Injected +8% dimensional expansion"

        # Add realistic 3D scanner noise (0.15 mm std)
        pts += rng.normal(0.0, 0.15, size=pts.shape)

        # Transform into scanner frame
        homog = np.hstack([pts, np.ones((len(pts), 1))])
        scan_pts = (global_pose @ homog.T).T[:, :3]

        spcd = o3d.geometry.PointCloud()
        spcd.points = o3d.utility.Vector3dVector(scan_pts)
        spcd.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=4.5, max_nn=30))
        scan_pcds[name] = spcd

    # Register scan datum back into nominal CAD frame
    T_scan_to_cad = register_datum(nominal_pcds[datum_name], scan_pcds[datum_name], voxel_size=1.5)

    part_reports: List[Dict] = []
    for name, nom_pcd in nominal_pcds.items():
        aligned_scan = o3d.geometry.PointCloud(scan_pcds[name])
        aligned_scan.transform(T_scan_to_cad)

        nom_pts = np.asarray(nom_pcd.points)
        scan_pts = np.asarray(aligned_scan.points)

        nom_center = nom_pts.mean(axis=0)
        scan_center = scan_pts.mean(axis=0)
        pos_err_mm = float(np.linalg.norm(scan_center - nom_center))

        nom_ext = nom_pts.max(axis=0) - nom_pts.min(axis=0)
        scan_ext = scan_pts.max(axis=0) - scan_pts.min(axis=0)
        max_dim_err_mm = float(np.max(np.abs(scan_ext - nom_ext)))

        # Local ICP for orientation delta
        local_icp = o3d.pipelines.registration.registration_icp(
            aligned_scan, nom_pcd, max_correspondence_distance=8.0, init=np.eye(4)
        )
        rot_err_deg = rotation_angle_deg(local_icp.transformation)

        passed = (pos_err_mm <= pos_tol_mm) and (max_dim_err_mm <= dim_tol_mm)
        part_reports.append({
            "component": name,
            "role": "DATUM" if name == datum_name else "INSPECTED",
            "injected_defect": injected_defects.get(name, "None"),
            "position_error_mm": round(pos_err_mm, 3),
            "max_dimension_error_mm": round(max_dim_err_mm, 3),
            "orientation_error_deg": round(rot_err_deg, 3),
            "status": "PASS" if passed else "FAIL",
        })

    return {
        "datum_part": datum_name,
        "tolerances_mm": {"position": pos_tol_mm, "dimension": dim_tol_mm},
        "datum_registration_angle_residual_deg": round(rotation_angle_deg(T_scan_to_cad @ np.linalg.inv(global_pose)), 4),
        "overall_status": "PASS" if all(p["status"] == "PASS" for p in part_reports) else "FAIL",
        "components": part_reports,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PS2 3D Metrology Proof-of-Concept")
    parser.add_argument("--mesh", type=str, default="", help="Optional path to .glb/.obj/.stl assembly")
    args = parser.parse_args()

    mesh_arg = Path(args.mesh) if args.mesh else None
    result = run_metrology_poc(mesh_path=mesh_arg)
    print(json.dumps(result, indent=2))