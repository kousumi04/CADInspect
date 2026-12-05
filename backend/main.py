"""
CADInspect — FastAPI Backend
Serves the screenshot-ready inspection UI, handles file uploads and sample runs,
executes the deterministic inspection engine, and attaches validated Groq explanations.
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.detector import run_inspection
from src.llm_explainer import explain_report

app = FastAPI(title="CADInspect API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static assets (frontend, data inputs, generated outputs)
app.mount("/static", StaticFiles(directory=str(ROOT_DIR / "frontend")), name="static")
app.mount("/data", StaticFiles(directory=str(ROOT_DIR / "data")), name="data")
app.mount("/outputs", StaticFiles(directory=str(ROOT_DIR / "outputs")), name="outputs")

SAMPLES = {
    "sample_00": {
        "label": "Sample 00 (Front View — All CAD Parts Present + Unmodeled Inner Bolt)",
        "bg": "data/BG_00.png",
        "fg": "data/FG_00.png",
        "mask": "data/Mask_00_00.bmp",
        "json": "data/metadata/0000.json",
    },
    "sample_01": {
        "label": "Sample 01 (Side Cover — 2 Missing M8 Bolts)",
        "bg": "data/BG_01.png",
        "fg": "data/FG_01.png",
        "mask": "data/Mask_00_01.bmp",
        "json": "data/metadata/0001.json",
    },
}


@app.get("/")
def serve_index():
    return FileResponse(str(ROOT_DIR / "frontend" / "index.html"))


@app.get("/api/samples")
def list_samples():
    return {"samples": [{"id": k, "label": v["label"]} for k, v in SAMPLES.items()]}


def _format_response(inspection_id: str, report: dict, ai_explanation: dict) -> dict:
    return {
        "inspection_id": inspection_id,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "report": report,
        "ai_explanation": ai_explanation,
    }


@app.post("/api/inspect/sample/{sample_id}")
def inspect_sample(sample_id: str, threshold: float = 25.5):
    if sample_id not in SAMPLES:
        raise HTTPException(status_code=404, detail=f"Unknown sample_id: {sample_id}")

    cfg = SAMPLES[sample_id]
    inspection_id = f"{sample_id.upper()}_{datetime.now().strftime('%H%M%S')}"

    report = run_inspection(
        bg_path=str(ROOT_DIR / cfg["bg"]),
        fg_path=str(ROOT_DIR / cfg["fg"]),
        mask_path=str(ROOT_DIR / cfg["mask"]),
        json_path=str(ROOT_DIR / cfg["json"]),
        output_prefix=inspection_id,
        score_threshold=threshold,
    )
    # Normalize input URLs for the browser
    report["inputs"] = {
        "bg": f"/{cfg['bg']}",
        "fg": f"/{cfg['fg']}",
        "mask": f"/{cfg['mask']}",
        "json": f"/{cfg['json']}",
    }
    report["outputs"] = {
        "real_present": f"/outputs/visualizations/{inspection_id}_real_present.png",
        "cad_present": f"/outputs/visualizations/{inspection_id}_cad_present.png",
        "real_absent": f"/outputs/visualizations/{inspection_id}_real_absent.png",
    }

    ai_explanation = explain_report(report)
    return _format_response(inspection_id, report, ai_explanation)


@app.post("/api/inspect/upload")
async def inspect_upload(
    bg_file: UploadFile = File(...),
    fg_file: UploadFile = File(...),
    mask_file: UploadFile = File(...),
    json_file: UploadFile = File(...),
    threshold: float = Form(25.5),
):
    inspection_id = f"INSP_{uuid.uuid4().hex[:6].upper()}"
    run_dir = ROOT_DIR / "outputs" / "inspections" / inspection_id
    run_dir.mkdir(parents=True, exist_ok=True)

    async def _save(upload: UploadFile) -> Path:
        dest = run_dir / upload.filename
        dest.write_bytes(await upload.read())
        return dest

    bg_path = await _save(bg_file)
    fg_path = await _save(fg_file)
    mask_path = await _save(mask_file)
    json_path = await _save(json_file)

    try:
        json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON metadata file: {exc}")

    report = run_inspection(
        bg_path=str(bg_path),
        fg_path=str(fg_path),
        mask_path=str(mask_path),
        json_path=str(json_path),
        output_prefix=inspection_id,
        score_threshold=threshold,
    )
    report["inputs"] = {
        "bg": f"/outputs/inspections/{inspection_id}/{bg_file.filename}",
        "fg": f"/outputs/inspections/{inspection_id}/{fg_file.filename}",
        "mask": f"/outputs/inspections/{inspection_id}/{mask_file.filename}",
        "json": f"/outputs/inspections/{inspection_id}/{json_file.filename}",
    }
    report["outputs"] = {
        "real_present": f"/outputs/visualizations/{inspection_id}_real_present.png",
        "cad_present": f"/outputs/visualizations/{inspection_id}_cad_present.png",
        "real_absent": f"/outputs/visualizations/{inspection_id}_real_absent.png",
    }

    ai_explanation = explain_report(report)
    return _format_response(inspection_id, report, ai_explanation)