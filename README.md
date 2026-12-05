# CADInspect

**CADInspect** is an assembly inspection prototype that compares a real product image with a corresponding CAD render and component mask. The repository contains a working browser-based 2D inspection workflow, a simulated 3D metrology proof of concept, and a high-level architecture for extending inspection to native CAD and real 3D scans.

> **Project status:** The 2D image workflow is implemented and runnable. The 3D workflow is a proof of concept operating on simulated data. Production 3D scanning, calibrated metrology, and GD&T verification are planned architecture, not delivered capabilities.

## Technology stack

| Area | Technologies | Role |
| --- | --- | --- |
| Frontend | HTML, CSS, vanilla JavaScript | Upload and sample-run controls, inspection summary, overlays, component table, print/save view |
| API | Python, FastAPI, Uvicorn | Sample and upload endpoints, static asset hosting, report response |
| 2D inspection | OpenCV, NumPy | Stencil processing, image feature scoring, anomaly regions, annotated images |
| Explanation | Groq SDK, optional `openai/gpt-oss-120b` | Natural-language summary of deterministic results, with offline fallback |
| 3D proof of concept | Open3D, Trimesh, NumPy | Mesh sampling, point-cloud registration, simulated component deviation checks |
| 3D architecture | Open CASCADE, Open3D, Three.js (proposed) | Candidate technologies for native CAD extraction, scan processing, and future visualization |

The browser UI is made up of [`frontend/index.html`](frontend/index.html), [`frontend/styles.css`](frontend/styles.css), and [`frontend/app.js`](frontend/app.js). It is served by the FastAPI backend; no frontend build step or JavaScript framework is required.

## At a glance

- Compare a **real assembly photo (BG)** with a **CAD render (FG)**, a **per-part stencil mask**, and **component metadata (JSON)**.
- Classify expected components as present, absent, uncertain, or not visible from the current view.
- Flag candidate extra physical features in real images where the CAD panel is smooth.
- Generate JSON reports and annotated image overlays.
- Run built-in assessment samples or upload a matching custom input set in the browser.
- Explore a separate 3D point-cloud metrology POC driven by simulated scans and injected defects.

## Application workflow

```mermaid
flowchart LR
    BG[Real photo: BG]
    FG[CAD render: FG]
    MASK[Stencil mask]
    META[Component metadata: JSON]
    UI[HTML/CSS/JavaScript UI]
    API[FastAPI service]
    DET[Deterministic OpenCV inspection]
    REPORT[JSON report + annotated images]
    EXPLAIN[Optional Groq explanation<br/>or deterministic fallback]
    VIEW[Browser results and print view]

    BG --> UI
    FG --> UI
    MASK --> UI
    META --> UI
    UI --> API
    API --> DET
    DET --> REPORT
    REPORT --> EXPLAIN
    REPORT --> VIEW
    EXPLAIN --> VIEW
```

## 2D assembly inspection

### Inputs

| Input | Meaning | Current expectation |
| --- | --- | --- |
| **BG** | Photograph of the real assembly | Same view and image dimensions as the CAD render and mask |
| **FG** | CAD render of the assembly | Corresponding camera/view to BG |
| **Mask** | Per-component segmentation/stencil image | `StencilValue` IDs encoded in the red channel |
| **JSON** | Part metadata | Maps stencil values to component names |

The upload API verifies that the metadata JSON parses, but it does not yet perform full image registration, alignment correction, or schema validation. Input consistency is important for interpretable results.

### Classification logic

`src/detector.py` uses component masks from the stencil image to inspect the corresponding real-image pixels. The current default minimum region size is **500 pixels** and the default presence score threshold is **25.5**.

| Status | Interpretation |
| --- | --- |
| `PRESENT` | The visible region has enough image evidence, or is a large structural panel treated as present by the current heuristic. |
| `ABSENT` | The visible component mask has sufficient area, but its image score is below threshold. |
| `UNCERTAIN` | The mask covers fewer than 500 pixels, so the component is too small or partially occluded for a reliable decision. |
| `NOT_VISIBLE` | The component has no pixels in the supplied mask for this view. This is reported separately from missing. |
| `EXTRA_IN_REAL` | An edge-like feature is detected on an eligible CAD panel in BG where FG is comparatively smooth. |

For non-panel parts, the presence score is computed as:

```text
presence_score = mean(Sobel gradient magnitude in BG) + 0.5 × grayscale intensity standard deviation in BG
```

The extra-feature pass restricts its search to eroded structural panel areas and excludes modeled small parts and prominent CAD seams. It groups candidate pixels into regions and filters by region size and aspect ratio. Both checks are image heuristics; lighting, reflections, texture, alignment, and occlusion can affect their output. Thresholds should be calibrated for a target camera and assembly before operational use.

### Results and visual encoding

The engine writes a JSON report containing per-part scores, bounding boxes, statuses, summary counts, and extra-region data. It also writes three overlays under `outputs/visualizations/`:

- **Real image — present:** detected present-part outlines in green.
- **CAD image — present:** corresponding expected-part outlines in green.
- **Real image — discrepancies:** absent parts in red and extra candidate regions in yellow.

Reports are written under `outputs/reports/`. The web interface presents input previews, summary KPIs, overlays, a component-wise table, optional explanation text, and a print/save view.

### Screenshots

These are saved browser captures of assessment runs. Their displayed totals are snapshots of those particular runs; rerunning the current code or changing the environment/threshold can produce different output.

**Sample 00 — front view**

![CADInspect Sample 00 inspection report](ps-1-outputs/output-sample-00-given.png)

**Sample 01 — missing bolts**

![CADInspect Sample 01 inspection report showing two absent bolts](ps-1-outputs/output-sample-01-given.png)

### Recorded sample baseline

The following baseline counts are from the saved reports for the default detector settings. `UNCERTAIN` and `NOT_VISIBLE` are not treated as confirmed missing parts.

| Sample | Expected | Present | Confirmed missing | Uncertain | Not visible | Extra regions | Overall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Sample 00 — front view | 32 | 17 | 0 | 12 | 3 | 4 | FAIL — extra regions |
| Sample 01 — side cover | 32 | 11 | 2 | 9 | 10 | 3 | FAIL — missing parts and extra regions |

These are sample-specific outcomes, not general accuracy claims. The screenshot captures are historical UI runs and may not exactly match the baseline rows above.

## 3D metrology proof of concept

`src/ps2_metrology_poc.py` is a standalone proof of concept for component-level 3D deviation checks. It loads a mesh scene (or creates a small synthetic assembly), samples mesh surfaces into point clouds, simulates a global scan pose and noise, injects example defects, aligns a datum, and reports position, orientation, and dimension deviations against configurable tolerances.

```mermaid
flowchart LR
    MESH[Mesh assembly<br/>GLB or built-in synthetic model]
    SAMPLE[Sample mesh surfaces<br/>and create point clouds]
    SIM[Simulate scan pose,<br/>noise, and injected defects]
    DATUM[Register using selected datum<br/>RANSAC + point-to-plane ICP]
    MET[Compare component position,<br/>orientation, and dimensions]
    DECISION[Apply POC tolerances<br/>PASS / FAIL]
    JSON[Print structured JSON result]

    MESH --> SAMPLE --> SIM --> DATUM --> MET --> DECISION --> JSON
```

This POC is useful for exercising the 3D processing path and demonstrating sensitivity to known synthetic deviations. It does **not** read a physical scanner, perform a validated CAD-to-scan measurement, or establish production measurement uncertainty. Mesh dimensions are normalized to a 200 mm reference in the current loader, so the resulting units are demonstration units unless the model scale is independently known.

An input readiness utility, `src/input_validator.py`, scans a directory for CAD/mesh, point-cloud, metadata, tolerance, and calibration files and reports missing inputs or blockers for a future 3D workflow.

## High-level 3D architecture

The proposed future workflow is documented in [`docs/PS2_High_Level_Architecture.md`](docs/PS2_High_Level_Architecture.md). It describes two possible input paths: native CAD with a measured point cloud, or a temporary 2D assessment-data proxy path. A datum-locked global transform is intended to prevent a defective component from influencing overall registration; part-level deviations are then compared with tolerances and measurement uncertainty.

```mermaid
flowchart TB
    subgraph INPUTS[Input paths]
        CAD[Native CAD assembly<br/>STEP / IGES]
        SCAN[Measured multi-view scan<br/>PLY / PCD]
        ASSESS[Assessment images + mask + JSON]
        PROXY[Proxy mesh bridge<br/>2D-constrained demonstration]
        ASSESS --> PROXY
    end

    CAD --> EXTRACT[CAD geometry and part metadata]
    PROXY --> EXTRACT
    SCAN --> PREP[Point-cloud cleanup,<br/>normals, coverage QA]
    EXTRACT --> DATUM[Datum-based global registration]
    PREP --> DATUM
    DATUM --> PART[Per-component local comparison]
    PART --> METRICS[Position, orientation,<br/>dimension and coverage metrics]
    METRICS --> TOL[Tolerance and uncertainty decision]
    TOL --> REPORT[Deterministic report]
    REPORT --> VIS[3D deviation visualization]
    REPORT --> EXPLAIN[Optional explanation layer]
```

The 2D proxy path and production components in this diagram describe the proposed architecture. The repository currently contains proxy GLB assets and a simulated 3D POC; it does not contain a complete native STEP/IGES extraction pipeline, scanner registration against measured data, GD&T engine, or Three.js deviation viewer.

## Getting started: 2D application

**Requirements:** Python 3.10 or newer is recommended.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
uvicorn backend.main:app --reload
```

Open <http://127.0.0.1:8000>. Choose a built-in sample and select **Run Inspection**, or expand the upload panel and provide a matching BG, FG, mask, and JSON metadata set. Generated reports and overlays are stored in `outputs/`.

### Optional Groq explanation

The inspection engine remains the source of truth. If no `GROQ_API_KEY` is configured, the service returns a deterministic explanation based on the report. To enable the optional Groq request, place a `.env` file in the repository root:

```dotenv
GROQ_API_KEY=your_groq_api_key
# Optional; default is openai/gpt-oss-120b
GROQ_MODEL=openai/gpt-oss-120b
```

The explanation layer validates the reported confirmed-missing component list against deterministic results and falls back to a local summary if the API is unavailable.

## Getting started: 3D POC

The 3D script needs `open3d` and `trimesh`, which are not included in the current `requirements.txt` for the 2D app. Install them in the environment where you want to run the POC:

```powershell
pip install open3d trimesh
python src/ps2_metrology_poc.py
```

To use a bundled proxy scene instead of the built-in synthetic assembly:

```powershell
python src/ps2_metrology_poc.py --mesh data/sample_00/proxy_sample_00.glb
```

## Repository layout

```text
backend/
  main.py                         FastAPI application, sample and upload routes
frontend/
  index.html                      Page structure and controls
  styles.css                      Responsive dark report UI and print styling
  app.js                          API calls and dynamic report rendering
src/
  detector.py                     Deterministic 2D inspection and output generation
  llm_explainer.py                Optional Groq explanation and fallback
  input_validator.py              3D input directory assessment utility
  ps2_metrology_poc.py             Simulated 3D metrology demonstration
data/
  BG_*.png, FG_*.png               Assessment real photos and CAD renders
  Mask_*.bmp                       Per-component stencil masks
  metadata/*.json                  Component names and stencil IDs
docs/
  PS2_High_Level_Architecture.md   Proposed 3D inspection architecture
ps-1-outputs/                      Saved browser screenshot captures
outputs/                           Generated reports, overlays, and uploaded inputs
requirements.txt                   Python dependencies for the main application
```

## Scope and limitations

- The 2D detector relies on a matching view and pre-aligned images; it does not estimate camera pose or compensate for perspective.
- Small/occluded regions and components absent from a single camera view cannot be conclusively assessed from that view.
- The current presence and extra-region methods are image heuristics that may need per-setup calibration.
- The API accepts uploaded filenames and stores inputs under `outputs/inspections/`; use trusted inputs in this prototype environment.
- The optional language model explains report data; it does not make geometric inspection decisions.
- The 3D POC uses simulated scans and injected defects. It is not validated against physical measurement equipment.

