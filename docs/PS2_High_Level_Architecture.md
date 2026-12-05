# CADInspect — Problem Statement 2: High-Level 3D Metrology Architecture

## 1. Objective & Scope
While **Problem Statement 1** (`src/detector.py` + `src/llm_explainer.py` + FastAPI UI) verifies 2D component presence, absence, and unmodeled extra features from a single camera view, **Problem Statement 2** addresses whether present assembly components sit at their **correct 3D positions and orientations** and meet **engineering dimensional tolerances** relative to the nominal CAD model.

Because the assessment dataset was supplied as **2D inputs** (`BG`, `FG`, `Mask`, and `JSON` metadata) rather than native 3D CAD/scanner files, this architecture prioritizes a **2D-first / 2D-to-3D proxy bridge** that works immediately on 2D assessment data while scaling cleanly to calibrated multi-view 2D/3D metrology when 3D scans or native CAD models are available.

---

## 2. Why Single-View 2D RGB Inspection Is Insufficient for 3D Metrology
* **Depth & Scale Ambiguity:** Perspective projection collapses 3D depth ($Z$) onto a 2D image plane; a smaller fastener closer to the lens can match the pixel footprint of a larger fastener further away.
* **Perspective Foreshortening:** Off-axis camera angles distort apparent bolt lengths, hole diameters, flange circularity, and center-to-center spacing.
* **Self-Occlusion & Hidden Surfaces:** Internal features, rear faces, and parts behind flanges cannot be measured reliably from a single 2D viewpoint.

---

## 3. High-Level System Architecture

```mermaid
flowchart TB
    subgraph P2D["1. 2D Assessment Data & Proxy Bridge (Primary Path)"]
        A1["2D Assessment Inputs<br/>(BG, FG, Red-Channel Mask, JSON)"]
        A2["2D-to-3D Proxy Reconstruction<br/>(Blender Proxy Builder: build_proxy_from_json.py)<br/>• Maps StencilValue centroids &amp; scale<br/>• Reconstructs named component meshes<br/>• Exports proxy .GLB"]
        A1 --> A2
    end

    subgraph CAD3D["2. Optional Native 3D / Multi-View Scan Path"]
        B1["Native CAD (.STEP / .IGES / .GLB)<br/>&amp; 3D Point Cloud (.PLY / .PCD)"]
        B2["Point Cloud Preprocessor (Open3D / Trimesh)<br/>• Noise filtering &amp; normals<br/>• Voxel downsampling &amp; coverage QA"]
        B1 --> B2
    end

    subgraph REG["3. Datum-Locked Registration"]
        C1["Primary Datum Isolation<br/>(Fixed Base / Housing Frame)"]
        C2["Global FPFH + RANSAC<br/>&rarr; Point-to-Plane ICP<br/>(Locks Global Transform T_global)"]
        C1 --> C2
    end

    subgraph MET["4. Per-Component Metrology Engine"]
        D1["Transform Parts via T_global<br/>&amp; Extract Local Regions"]
        D2["Visibility &amp; Density Guard<br/>(Sufficient points &rarr; Measure;<br/>Low points &rarr; UNCERTAIN)"]
        D3["Deviation Calculator<br/>• Position Error (E_pos)<br/>• Orientation Error (&Delta;&theta;)<br/>• Dimensional Error (L, W, H, D)"]
        D1 --> D2 --> D3
    end

    subgraph OUT["5. Decision, Reporting & AI Layer"]
        E1["Tolerance Gate<br/>(Measured Error + U_scanner vs. Tol)<br/>PASS / FAIL / UNCERTAIN"]
        E2["Deterministic JSON Report<br/>&amp; FastAPI / Three.js Visualization"]
        E3["Groq AI Explanation Layer (openai/gpt-oss-120b)<br/>Strictly bound to JSON output"]
        E1 --> E2 --> E3
    end

    A2 --> C1
    B2 --> C1
    C2 --> D1
    D3 --> E1
```

---

## 4. Core Architectural Design Decisions

### 4.1 2D-First Approach & 2D-to-3D Proxy Conversion
When an inspection workflow starts from 2D assessment data rather than a full 3D scan:
1. **2D-Constrained Checks:** Calibrated 2D pixel-to-millimeter measurements (via fiducial scale or known datum dimensions) can estimate planar 2D centroid shifts ($\Delta x, \Delta y$) and projected bounding extents, while explicitly flagging depth ($Z$) and out-of-plane tilt as unobservable from a single 2D view.
2. **2D-to-3D Proxy Bridge (`build_proxy_from_json.py`):** To exercise the 3D registration and per-part tolerance engine (`src/ps2_metrology_poc.py`) directly on the 2D assessment dataset, each `StencilValue` entry in the assessment `JSON` and `Mask` is converted into a named 3D proxy mesh (positioned from normalized mask coordinates with a structural datum reference) and exported as a `.glb` assembly (`proxy_sample_00.glb`, `proxy_sample_01.glb`).

### 4.2 Datum-Locked Registration (Preventing Error Smearing)
Running Iterative Closest Point (ICP) across *all* components simultaneously allows a shifted or oversized sub-part to pull the global alignment off-center, masking genuine defects.
* **Design Rule:** Estimate and lock the rigid transformation $T_{\text{global}}$ using **only the primary structural datum** (such as `Assembly_Datum_Housing_Mesh` or the primary base housing) via FPFH feature matching + RANSAC followed by Point-to-Plane ICP.
* **Symmetry Handling:** If a single datum part is radially symmetric (such as a cylindrical barrel), fuse rigid non-symmetric base features/flanges into the datum set or provide a rough fixture pose prior so rotational ambiguity is resolved.

### 4.3 Metrology Error Metrics
For each component transformed into the datum-aligned coordinate frame:
* **Position Error:**
  $$E_{\text{pos}} = \|\mathbf{p}_{\text{scan}} - \mathbf{p}_{\text{cad}}\|_2 = \sqrt{(x_r - x_c)^2 + (y_r - y_c)^2 + (z_r - z_c)^2}$$
* **Orientation Error:** Comparing measured rotation $R_r$ against nominal CAD rotation $R_c$:
  $$\Delta\theta = \arccos\!\left(\text{clip}\!\left(\frac{\text{tr}(R_c^{\top} R_r) - 1}{2},\, -1,\, 1\right)\right)$$
* **Dimensional Error:** Computed from bounding extents / fitted geometric primitives (such as cylinders for bolts/bores and planes/boxes for covers, plates, and housings) and point-to-surface distances.

### 4.4 Tolerance Decision & Occlusion Guard
* **Pass/Fail Rule:** A measured component passes only when $\text{Error}_{\text{measured}} + U_{\text{scanner}} \le \text{Tolerance}_{\text{GD\&T}}$, accounting for sensor/measurement uncertainty $U_{\text{scanner}}$.
* **Uncertain Guard:** If a component's region has insufficient observations or coverage due to occlusion, it is classified as **`UNCERTAIN`** rather than falsely passed or failed.
* **AI Separation:** The deterministic metrology engine is the sole source of truth; the LLM layer (`openai/gpt-oss-120b` via Groq) only summarizes validated JSON results and recommended corrective actions.

---

## 5. Technology Stack (2D-First Prototype to 3D Production)
| Stage | 2D-First Prototype & Bridge | Full 3D Production Scale-Up |
| :--- | :--- | :--- |
| **Input & Geometry** | Assessment 2D `BG`/`FG`/`Mask`/`JSON` + Blender `.glb` proxy builder + `trimesh` | Native `.STEP`/`.IGES` CAD (Open CASCADE) + structured-light / multi-view 3D scans (`.PLY`/`.PCD`) |
| **Registration & Metrology** | `open3d` (FPFH + RANSAC + Point-to-Plane ICP) + `numpy` / `scipy` | Same `open3d` + `scipy` pipeline with calibrated scanner uncertainty $U_{\text{scanner}}$ & GD&T tables |
| **Backend & UI** | FastAPI backend + inspection reporting UI | FastAPI service layer + Three.js (`WebGLRenderer`) 3D deviation heatmap |
| **Explanation Layer** | Groq API (`openai/gpt-oss-120b`) bound to deterministic JSON | Groq API (`openai/gpt-oss-120b`) with schema & deterministic cross-check guardrails |

---

## 6. Proof-of-Concept Validation on Assessment Data (`Sample 00` & `Sample 01`)
To validate `src/ps2_metrology_poc.py` across both assessment assemblies, the 2D assessment metadata/masks from **Sample 00** and **Sample 01** were converted into `proxy_sample_00.glb` and `proxy_sample_01.glb` (normalized to a `200 mm` reference scale with `2.0 mm` position and dimension tolerances) and evaluated with a simulated scan pose offset, `0.15 mm` Gaussian noise, and two injected defects per run:
* **Sample 00 (`proxy_sample_00.glb`):**
  * `box_Mesh`: Injected `+4.5 mm` X-axis position shift → caught as **`FAIL`** (`position_error_mm: 4.484`).
  * `hex nut style 1 gradeab_iso-7_BRep_1.001_Mesh`: Injected `+8%` dimensional expansion → caught as **`FAIL`** (`max_dimension_error_mm: 4.973`).
  * Remaining 31 components & datum (`Assembly_Datum_Housing_Mesh`): Passed within tolerance.
* **Sample 01 (`proxy_sample_01.glb`):**
  * `Box_Mesh`: Injected `+4.5 mm` X-axis position shift → caught as **`FAIL`** (`position_error_mm: 4.479`).
  * `Side cover-1_Mesh`: Injected `+8%` dimensional expansion → caught as **`FAIL`** (`max_dimension_error_mm: 6.726`).
  * Remaining 31 components & datum (`Assembly_Datum_Housing_Mesh`): Passed within tolerance.

### Sample 00 Proof-of-Concept Output
```json
(venv) C:\Users\kousu\Desktop\CADInspect>python src/ps2_metrology_poc.py --mesh "C:\Users\kousu\Desktop\CADInspect\data\sample_00\proxy_sample_00.glb"
{
  "datum_part": "Assembly_Datum_Housing_Mesh",
  "tolerances_mm": {
    "position": 2.0,
    "dimension": 2.0
  },
  "datum_registration_angle_residual_deg": 24.0031,
  "overall_status": "FAIL",
  "components": [
    {
      "component": "Assembly_Datum_Housing_Mesh",
      "role": "DATUM",
      "injected_defect": "None",
      "position_error_mm": 0.013,
      "max_dimension_error_mm": 0.939,
      "orientation_error_deg": 0.004,
      "status": "PASS"
    },
    {
      "component": "box_Mesh",
      "role": "INSPECTED",
      "injected_defect": "Injected +4.5 mm X-axis position shift",
      "position_error_mm": 4.484,
      "max_dimension_error_mm": 0.91,
      "orientation_error_deg": 0.007,
      "status": "FAIL"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.001_Mesh",
      "role": "INSPECTED",
      "injected_defect": "Injected +8% dimensional expansion",
      "position_error_mm": 0.011,
      "max_dimension_error_mm": 4.973,
      "orientation_error_deg": 0.234,
      "status": "FAIL"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.002_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.014,
      "max_dimension_error_mm": 0.875,
      "orientation_error_deg": 0.018,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.003_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.038,
      "max_dimension_error_mm": 0.645,
      "orientation_error_deg": 0.139,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.004_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.021,
      "max_dimension_error_mm": 0.44,
      "orientation_error_deg": 0.217,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.017_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.013,
      "max_dimension_error_mm": 0.748,
      "orientation_error_deg": 0.007,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.018_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.02,
      "max_dimension_error_mm": 0.976,
      "orientation_error_deg": 0.069,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.019_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.024,
      "max_dimension_error_mm": 0.789,
      "orientation_error_deg": 0.015,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.020_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.021,
      "max_dimension_error_mm": 0.994,
      "orientation_error_deg": 0.023,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.021_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.017,
      "max_dimension_error_mm": 0.822,
      "orientation_error_deg": 0.026,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.027_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.025,
      "max_dimension_error_mm": 0.913,
      "orientation_error_deg": 0.015,
      "status": "PASS"
    },
    {
      "component": "hex nut style 1 gradeab_iso-7_BRep_1.028_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.013,
      "max_dimension_error_mm": 0.646,
      "orientation_error_deg": 0.037,
      "status": "PASS"
    },
    {
      "component": "large_washer_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.019,
      "max_dimension_error_mm": 0.947,
      "orientation_error_deg": 0.014,
      "status": "PASS"
    },
    {
      "component": "large_washer_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.011,
      "max_dimension_error_mm": 1.067,
      "orientation_error_deg": 0.038,
      "status": "PASS"
    },
    {
      "component": "large_washer_3_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.03,
      "max_dimension_error_mm": 0.691,
      "orientation_error_deg": 0.037,
      "status": "PASS"
    },
    {
      "component": "large_washer_4_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.015,
      "max_dimension_error_mm": 0.809,
      "orientation_error_deg": 0.013,
      "status": "PASS"
    },
    {
      "component": "large_washer_5_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.02,
      "max_dimension_error_mm": 0.926,
      "orientation_error_deg": 0.03,
      "status": "PASS"
    },
    {
      "component": "M8_nuts_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.029,
      "max_dimension_error_mm": 0.651,
      "orientation_error_deg": 0.214,
      "status": "PASS"
    },
    {
      "component": "M8_nuts_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.021,
      "max_dimension_error_mm": 0.522,
      "orientation_error_deg": 0.163,
      "status": "PASS"
    },
    {
      "component": "M8_nuts_3_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.011,
      "max_dimension_error_mm": 0.541,
      "orientation_error_deg": 0.06,
      "status": "PASS"
    },
    {
      "component": "M8_nuts_4_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.026,
      "max_dimension_error_mm": 0.468,
      "orientation_error_deg": 0.241,
      "status": "PASS"
    },
    {
      "component": "M8_nuts_5_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.016,
      "max_dimension_error_mm": 0.542,
      "orientation_error_deg": 0.319,
      "status": "PASS"
    },
    {
      "component": "M8_nuts_6_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.028,
      "max_dimension_error_mm": 0.726,
      "orientation_error_deg": 0.433,
      "status": "PASS"
    },
    {
      "component": "M10_nuts_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.015,
      "max_dimension_error_mm": 0.581,
      "orientation_error_deg": 0.246,
      "status": "PASS"
    },
    {
      "component": "M10_nuts_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.024,
      "max_dimension_error_mm": 0.576,
      "orientation_error_deg": 0.234,
      "status": "PASS"
    },
    {
      "component": "M10_nuts_3_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.021,
      "max_dimension_error_mm": 0.559,
      "orientation_error_deg": 0.069,
      "status": "PASS"
    },
    {
      "component": "M10_nuts_4_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.017,
      "max_dimension_error_mm": 0.643,
      "orientation_error_deg": 0.18,
      "status": "PASS"
    },
    {
      "component": "M10_nuts_5_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.012,
      "max_dimension_error_mm": 0.583,
      "orientation_error_deg": 0.125,
      "status": "PASS"
    },
    {
      "component": "side_cover_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.043,
      "max_dimension_error_mm": 0.608,
      "orientation_error_deg": 0.264,
      "status": "PASS"
    },
    {
      "component": "slanted_plate_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.019,
      "max_dimension_error_mm": 0.598,
      "orientation_error_deg": 0.267,
      "status": "PASS"
    },
    {
      "component": "small_washer_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.036,
      "max_dimension_error_mm": 0.694,
      "orientation_error_deg": 0.337,
      "status": "PASS"
    },
    {
      "component": "small_washer_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.024,
      "max_dimension_error_mm": 0.638,
      "orientation_error_deg": 0.317,
      "status": "PASS"
    }
  ]
}
```

### Sample 01 Proof-of-Concept Output
```json
(venv) C:\Users\kousu\Desktop\CADInspect>python src/ps2_metrology_poc.py --mesh "C:\Users\kousu\Desktop\CADInspect\data\sample_01\proxy_sample_01.glb"
{
  "datum_part": "Assembly_Datum_Housing_Mesh",
  "tolerances_mm": {
    "position": 2.0,
    "dimension": 2.0
  },
  "datum_registration_angle_residual_deg": 23.9942,
  "overall_status": "FAIL",
  "components": [
    {
      "component": "Assembly_Datum_Housing_Mesh",
      "role": "DATUM",
      "injected_defect": "None",
      "position_error_mm": 0.011,
      "max_dimension_error_mm": 1.036,
      "orientation_error_deg": 0.01,
      "status": "PASS"
    },
    {
      "component": "Bolts_M8_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.021,
      "max_dimension_error_mm": 0.806,
      "orientation_error_deg": 0.025,
      "status": "PASS"
    },
    {
      "component": "Bolts_M8_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.012,
      "max_dimension_error_mm": 0.664,
      "orientation_error_deg": 0.006,
      "status": "PASS"
    },
    {
      "component": "Bolts_M8_3_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.013,
      "max_dimension_error_mm": 0.703,
      "orientation_error_deg": 0.013,
      "status": "PASS"
    },
    {
      "component": "Bolts_M8_4_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.013,
      "max_dimension_error_mm": 0.722,
      "orientation_error_deg": 0.029,
      "status": "PASS"
    },
    {
      "component": "Bolts_M8_5_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.018,
      "max_dimension_error_mm": 1.116,
      "orientation_error_deg": 0.013,
      "status": "PASS"
    },
    {
      "component": "Bolts_M8_6_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.016,
      "max_dimension_error_mm": 0.926,
      "orientation_error_deg": 0.01,
      "status": "PASS"
    },
    {
      "component": "Bolts_M10_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.021,
      "max_dimension_error_mm": 0.844,
      "orientation_error_deg": 0.079,
      "status": "PASS"
    },
    {
      "component": "Bolts_M10_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.019,
      "max_dimension_error_mm": 0.846,
      "orientation_error_deg": 0.005,
      "status": "PASS"
    },
    {
      "component": "Bolts_M10_3_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.019,
      "max_dimension_error_mm": 0.46,
      "orientation_error_deg": 0.154,
      "status": "PASS"
    },
    {
      "component": "Bolts_M10_4_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.019,
      "max_dimension_error_mm": 0.575,
      "orientation_error_deg": 0.195,
      "status": "PASS"
    },
    {
      "component": "Bolts_M10_5_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.02,
      "max_dimension_error_mm": 0.631,
      "orientation_error_deg": 0.228,
      "status": "PASS"
    },
    {
      "component": "Box_Mesh",
      "role": "INSPECTED",
      "injected_defect": "Injected +4.5 mm X-axis position shift",
      "position_error_mm": 4.479,
      "max_dimension_error_mm": 1.09,
      "orientation_error_deg": 0.009,
      "status": "FAIL"
    },
    {
      "component": "Large_washer-1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.022,
      "max_dimension_error_mm": 0.841,
      "orientation_error_deg": 0.276,
      "status": "PASS"
    },
    {
      "component": "Large_washer-2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.014,
      "max_dimension_error_mm": 0.99,
      "orientation_error_deg": 0.005,
      "status": "PASS"
    },
    {
      "component": "Large_washer-3_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.039,
      "max_dimension_error_mm": 0.549,
      "orientation_error_deg": 0.371,
      "status": "PASS"
    },
    {
      "component": "Large_washer-4_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.019,
      "max_dimension_error_mm": 0.558,
      "orientation_error_deg": 0.335,
      "status": "PASS"
    },
    {
      "component": "Large_washer-5_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.019,
      "max_dimension_error_mm": 0.992,
      "orientation_error_deg": 0.018,
      "status": "PASS"
    },
    {
      "component": "Nuts_M8_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.025,
      "max_dimension_error_mm": 0.599,
      "orientation_error_deg": 0.193,
      "status": "PASS"
    },
    {
      "component": "Nuts_M8_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.013,
      "max_dimension_error_mm": 0.569,
      "orientation_error_deg": 0.16,
      "status": "PASS"
    },
    {
      "component": "Nuts_M8_3_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.016,
      "max_dimension_error_mm": 0.421,
      "orientation_error_deg": 0.111,
      "status": "PASS"
    },
    {
      "component": "Nuts_M8_4_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.018,
      "max_dimension_error_mm": 0.59,
      "orientation_error_deg": 0.351,
      "status": "PASS"
    },
    {
      "component": "Nuts_M8_5_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.029,
      "max_dimension_error_mm": 0.442,
      "orientation_error_deg": 0.196,
      "status": "PASS"
    },
    {
      "component": "Nuts_M8_6_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.013,
      "max_dimension_error_mm": 0.92,
      "orientation_error_deg": 0.007,
      "status": "PASS"
    },
    {
      "component": "Nuts_M10_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.016,
      "max_dimension_error_mm": 0.519,
      "orientation_error_deg": 0.162,
      "status": "PASS"
    },
    {
      "component": "Nuts_M10_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.017,
      "max_dimension_error_mm": 0.942,
      "orientation_error_deg": 0.013,
      "status": "PASS"
    },
    {
      "component": "Nuts_M10_3_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.022,
      "max_dimension_error_mm": 0.937,
      "orientation_error_deg": 0.014,
      "status": "PASS"
    },
    {
      "component": "Nuts_M10_4_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.019,
      "max_dimension_error_mm": 0.694,
      "orientation_error_deg": 0.221,
      "status": "PASS"
    },
    {
      "component": "Nuts_M10_5_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.018,
      "max_dimension_error_mm": 0.945,
      "orientation_error_deg": 0.013,
      "status": "PASS"
    },
    {
      "component": "Side cover 2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.014,
      "max_dimension_error_mm": 1.001,
      "orientation_error_deg": 0.019,
      "status": "PASS"
    },
    {
      "component": "Side cover-1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "Injected +8% dimensional expansion",
      "position_error_mm": 0.015,
      "max_dimension_error_mm": 6.726,
      "orientation_error_deg": 0.243,
      "status": "FAIL"
    },
    {
      "component": "Small_Washer_1_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.027,
      "max_dimension_error_mm": 0.61,
      "orientation_error_deg": 0.245,
      "status": "PASS"
    },
    {
      "component": "Small_Washer_2_Mesh",
      "role": "INSPECTED",
      "injected_defect": "None",
      "position_error_mm": 0.03,
      "max_dimension_error_mm": 0.485,
      "orientation_error_deg": 0.109,
      "status": "PASS"
    }
  ]
}
```