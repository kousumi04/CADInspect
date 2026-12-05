# CADInspect

**CADInspect** is a prototype for comparing an assembled product photograph with its CAD reference. It combines a working 2D component inspection application with a separate 3D metrology proof of concept and a documented path toward production 3D inspection.

## What is built

### 2D assembly inspection — runnable application

The current application compares four aligned inputs:

- **BG** — photograph of the real assembly
- **FG** — CAD render from the matching view
- **Mask** — per-component stencil image, with stencil IDs in the red channel
- **JSON** — component names and stencil IDs

The deterministic inspection engine in `src/detector.py` reports:

- **PRESENT** — sufficient image evidence for an expected component
- **ABSENT** — a visible component region falls below the configured presence-score threshold
- **UNCERTAIN** — the mask region is too small to assess reliably (fewer than 500 pixels by default)
- **NOT_VISIBLE** — the component has no pixels in this view
- **EXTRA_IN_REAL** — an edge-like region on a CAD panel appears in the real image without a corresponding modeled feature

It writes a structured JSON report and annotated images. The FastAPI service exposes sample runs and custom file uploads, and the browser interface presents the inputs, results, and downloadable/printable report view.

The presence score combines average Sobel edge magnitude and grayscale intensity variation within the component mask. Its default decision threshold is 25.5. This is an image-based heuristic, so camera alignment, lighting, surface finish, masks, and threshold calibration affect results; it is not a substitute for calibrated industrial metrology.

### 3D metrology — proof of concept and architecture

`src/ps2_metrology_poc.py` demonstrates a synthetic 3D scan workflow using mesh point sampling, a datum registration step, and per-component position, orientation, and dimension comparisons. It can load a mesh scene such as the included proxy GLB files, or use a small built-in synthetic assembly. The POC simulates scan noise and injected defects; it is not a real scanner inspection pipeline.

`src/input_validator.py` assesses whether a data directory contains inputs needed for a future 3D workflow. The design for native CAD and real point-cloud inspection is documented in [`docs/PS2_High_Level_Architecture.md`](docs/PS2_High_Level_Architecture.md). Native STEP/IGES extraction, calibrated scan ingestion, scanner uncertainty, production tolerance handling, and 3D visualization are architectural direction, not complete features of the current application.

## Sample data and current results

Two aligned assessment samples are included under `data/`. The results below are the current baseline recorded for the default 2D detector settings; `UNCERTAIN` and `NOT_VISIBLE` parts are not counted as confirmed missing.

| Sample | Expected | Present | Confirmed missing | Uncertain | Not visible | Extra regions | Overall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Sample 00 — front view | 32 | 17 | 0 | 12 | 3 | 4 | FAIL — extra regions |
| Sample 01 — side cover | 32 | 11 | 2 | 9 | 10 | 3 | FAIL — missing components and extra regions |

Use the application to regenerate reports for the current code and environment. These counts are sample-specific, not general accuracy claims.

## Run the 2D application

Python 3.10 or newer is recommended.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
uvicorn backend.main:app --reload
```

Open <http://127.0.0.1:8000>. Select a sample and run an inspection, or upload a matching BG, FG, mask, and metadata JSON set. The output reports and annotated images are written under `outputs/`.

Groq explanations are optional. Without a key, the application returns a deterministic summary. To enable the optional API explanation, create a `.env` file in the project root:

```dotenv
GROQ_API_KEY=your_groq_api_key
# Optional; defaults to openai/gpt-oss-120b
GROQ_MODEL=openai/gpt-oss-120b
```

## Run the 3D proof of concept

The 3D script has additional dependencies that are not currently listed in `requirements.txt`:

```powershell
pip install open3d trimesh
python src/ps2_metrology_poc.py
```

To use an included proxy mesh:

```powershell
python src/ps2_metrology_poc.py --mesh data/sample_00/proxy_sample_00.glb
```

The POC normalizes mesh scale to a 200 mm reference and evaluates simulated data with injected defects. Treat its measurements as a demonstration of the code path, not measurements from a physical scan.

## Repository map

```text
backend/main.py                    FastAPI endpoints and static app hosting
frontend/                           Browser inspection and report interface
src/detector.py                     Deterministic 2D inspection and report generation
src/llm_explainer.py                Optional Groq explanation with fallback
src/input_validator.py              3D input/readiness assessment utility
src/ps2_metrology_poc.py             Simulated 3D metrology proof of concept
docs/PS2_High_Level_Architecture.md  Proposed 3D system architecture
data/                                Assessment images, masks, metadata, and proxy meshes
ps-1-outputs/                        Saved example inspection visualizations
```

## Inspection input expectations

For meaningful comparisons, BG, FG, and Mask should have matching dimensions and corresponding camera views. The mask must encode each component's `StencilValue` in its red channel; the JSON metadata must map those values to component names. The current upload endpoint checks that the JSON parses, but does not perform full image alignment or metadata-schema validation.

## License and status

This repository is an assessment/prototype project. No license or production deployment guarantees are specified here.
