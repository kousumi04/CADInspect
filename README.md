# CADInspect — Automated CAD-to-Real Assembly Verification & Inspection

## 1. Project Overview
**CADInspect** is an automated assembly inspection system built to solve two industrial quality-assurance problems:
1. **Problem Statement 1 (Working Code):** Bidirectional component presence and absence detection comparing a CAD render (`FG`), CAD stencil segmentation mask (`Mask`), and component metadata (`JSON`) against a real-world assembly photograph (`BG`).
2. **Problem Statement 2 (High-Level 3D Architecture):** A production 3D computer vision and metrology architecture for verifying component 3D positions, orientations, and engineering dimensions against CAD tolerances.

---

## 2. Problem Statement 1 — Working Implementation

### Methodology
Comparing a flat-shaded CAD render directly against a metallic real-world photograph using raw pixel subtraction or SSIM fails because specular highlights and stamped lettering on real fasteners create higher texture variance than smooth CAD polygons (and empty holes can appear smoother than real bolts).

CADInspect solves this with a **Bidirectional Inspection Engine** (`src/detector.py`):
1. **Stencil Extraction:** Reads per-part `StencilValue` IDs from the Red channel (`mask[:, :, 2]`) mapped to exact component names from `0000.json` / `0001.json`.
2. **Visibility & Occlusion Guard:**
   - `0 px` in mask → **`NOT_VISIBLE`** (occluded from this camera angle; never falsely flagged as missing).
   - `< 500 px` in mask → **`UNCERTAIN`** (tiny edge slivers cannot be reliably judged from a single 2D view).
3. **CAD → Real Presence Detection:** Evaluates internal Sobel gradient energy and intensity standard deviation inside each eroded component mask on `BG`:
   $$\text{Score} = \overline{\Vert{}\nabla I_{\text{BG}}\Vert{}} + 0.5 \cdot \sigma(I_{\text{BG}})$$
   Parts scoring below the validated threshold (`25.5`) are classified as **`ABSENT`** (highlighted in **Red** with exact JSON names). Present parts are highlighted in **Green** on both the Real and CAD images.
4. **Real → CAD Extra-Feature Detection (`EXTRA_IN_REAL`):** Scans flat structural CAD panels (excluding modeled fasteners and panel borders) for strong real-image edge blobs where the CAD surface is smooth, flagging unmodeled physical features in **Yellow** (e.g., the unmodeled inner-left fastener observed in `BG_00.png` vs. `FG_00.png`).
5. **Groq AI Explanation Layer (`src/llm_explainer.py`):** Strict architectural separation—`detector.py` is the sole source of truth. Groq (`openai/gpt-oss-120b`) translates the structured JSON report into operator-friendly explanations and corrective actions, with deterministic validation and automatic fallback if the API is unavailable.

### Verified Results on Assessment Samples
| Sample | Expected (JSON) | Present | Confirmed Missing | Uncertain (<500px) | Not Visible | Extra in Real | Overall |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Sample 00** (`BG_00` / `FG_00`) | 32 | 17 | **0** (`[]`) | 12 | 3 | 4 | **FAIL** (Extra features) |
| **Sample 01** (`BG_01` / `FG_01`) | 32 | 11 | **2** (`Bolts_M8_2`, `Bolts_M8_1`) | 9 | 10 | 3 | **FAIL** (Missing bolts) |

---

## 3. Problem Statement 2 — High-Level Architecture for Position & Dimension Verification

### Why 2D RGB Photographs Cannot Solve Problem Statement 2
A single uncalibrated 2D RGB photograph cannot reliably verify millimeter-level 3D positions or dimensions because of:
- **Scale Ambiguity:** Depth ($Z$) is lost during perspective projection; a smaller part closer to the camera projects to the same pixel size as a larger part further away.
- **Perspective & Foreshortening:** Off-axis viewing distorts bolt lengths, hole diameters, and washer concentricity.
- **Self-Occlusion:** Fasteners behind flanges or inside enclosures are invisible from a single viewpoint.

### Production 3D Inspection Architecture

```text
[3D CAD Assembly (.STEP / .IGES)]          [Multi-View 3D Scanner (.PLY / .PCD)]
               │                                            │
               ▼                                            ▼
  1. CAD Geometry Extraction (Open CASCADE)    2. Point Cloud Preprocessing (Open3D)
  - Parse B-Rep assembly tree & part IDs       - Statistical/radius outlier removal
  - Extract nominal centroids (x_c, y_c, z_c)  - Voxel downsampling & normal estimation
  - Extract nominal dimensions & tolerances    - Scan coverage & density QA check
               │                                            │
               └────────────────────┬───────────────────────┘
                                    ▼
             3. Global + Fine CAD-to-Real Registration (Fixed Datum)
             - Extract FPFH descriptors on stable base geometry (e.g., main box)
             - RANSAC global alignment -> Point-to-Plane ICP fine alignment
             - Lock global transform T_global (prevents hiding part-level shifts)
                                    │
                                    ▼
             4. Component-Wise 3D Presence & Metrology Engine
             - Transform each CAD part into scan frame via T_global
             - Crop local scan ROI -> evaluate surface coverage vs. occlusion
             - Compute 3D Position Error, Orientation Error, & Dimensional Error
             - Compare against supplied Engineering Tolerances (PASS / FAIL / UNCERTAIN)
                                    │
                                    ▼
             5. Reporting, 3D Heatmap Visualization & AI Explanation
             - Deterministic JSON report + Three.js 3D deviation heatmap
             - Groq LLM explanation layer (strictly bound to JSON output)