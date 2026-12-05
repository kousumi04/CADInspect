"""
CADInspect — Groq AI Explanation Layer
Strictly separates geometric inspection (source of truth) from LLM explanation.
Validates LLM output against the deterministic JSON report and degrades gracefully if unavailable.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


def _build_deterministic_fallback(report: Dict[str, Any], reason: str) -> Dict[str, Any]:
    s = report["summary"]
    missing = s.get("missing_part_names", [])
    extras = report.get("extra_in_real", [])
    uncertain = [p["name"] for p in report.get("parts", []) if p["status"] == "UNCERTAIN"]

    if missing:
        overall = (
            f"Inspection {report['sample']} FAILED: {len(missing)} confirmed missing component(s): "
            f"{', '.join(missing)}."
        )
    elif extras:
        overall = (
            f"Inspection {report['sample']} flagged {len(extras)} unmodeled extra feature(s) in the real image "
            f"with no confirmed missing CAD components."
        )
    else:
        overall = f"Inspection {report['sample']} PASSED: all visible CAD components are present."

    return {
        "ai_available": False,
        "provider": "groq",
        "model": DEFAULT_MODEL,
        "status_note": reason,
        "overall_explanation": overall,
        "confirmed_missing_components": missing,
        "uncertain_components": uncertain,
        "extra_in_real_regions": [e["region_id"] for e in extras],
        "corrective_recommendations": [
            f"Verify and install missing component: {m}" for m in missing
        ] or ["Review flagged extra regions or uncertain occluded parts visually."],
    }


def _validate_ai_response(ai_data: Dict[str, Any], report: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure the LLM never invents or omits confirmed missing components."""
    true_missing = set(report["summary"].get("missing_part_names", []))
    ai_missing = set(ai_data.get("confirmed_missing_components", []))

    validation_warnings: List[str] = []
    if ai_missing != true_missing:
        validation_warnings.append(
            "LLM missing-component list differed from deterministic engine; enforced deterministic list."
        )
        ai_data["confirmed_missing_components"] = sorted(true_missing)

    true_uncertain = [p["name"] for p in report.get("parts", []) if p["status"] == "UNCERTAIN"]
    ai_data["uncertain_components"] = true_uncertain
    ai_data["extra_in_real_regions"] = [e["region_id"] for e in report.get("extra_in_real", [])]
    ai_data["validation_warnings"] = validation_warnings
    return ai_data


def explain_report(report: Dict[str, Any]) -> Dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or api_key == "your_groq_api_key_here":
        return _build_deterministic_fallback(report, "GROQ_API_KEY not configured; using deterministic summary.")

    try:
        from groq import Groq

        client = Groq(api_key=api_key)

        compact_payload = {
            "sample": report["sample"],
            "overall_status": report["overall_status"],
            "summary": report["summary"],
            "absent_parts": [p for p in report["parts"] if p["status"] == "ABSENT"],
            "uncertain_parts": [p["name"] for p in report["parts"] if p["status"] == "UNCERTAIN"],
            "extra_in_real": report.get("extra_in_real", []),
        }

        system_prompt = (
            "You are an industrial assembly inspection explanation assistant. "
            "You ONLY explain the provided deterministic inspection JSON. "
            "NEVER invent component names, IDs, or measurements. "
            "NEVER classify UNCERTAIN parts as confirmed missing. "
            "Return valid JSON with exact keys: "
            "overall_explanation (string), "
            "confirmed_missing_components (list of exact names from absent_parts), "
            "uncertain_components (list of strings), "
            "extra_in_real_notes (string), "
            "corrective_recommendations (list of 2-4 concise actionable strings)."
        )

        completion = client.chat.completions.create(
            model=DEFAULT_MODEL,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(compact_payload)},
            ],
        )

        raw_text = completion.choices[0].message.content
        ai_data = json.loads(raw_text)
        ai_data["ai_available"] = True
        ai_data["provider"] = "groq"
        ai_data["model"] = DEFAULT_MODEL
        ai_data["status_note"] = "Validated against deterministic inspection report."
        return _validate_ai_response(ai_data, report)

    except Exception as exc:
        return _build_deterministic_fallback(report, f"Groq API unavailable: {exc}")


if __name__ == "__main__":
    for sample_name in ("sample_00", "sample_01"):
        rep_path = Path(f"outputs/reports/{sample_name}_report.json")
        if not rep_path.exists():
            print(f"Missing {rep_path}. Run src/detector.py first.")
            continue
        with rep_path.open("r", encoding="utf-8") as f:
            rep = json.load(f)
        explanation = explain_report(rep)
        out_path = Path(f"outputs/reports/{sample_name}_ai_explanation.json")
        with out_path.open("w", encoding="utf-8") as f:
            json.dump(explanation, f, indent=2)
        print(f"\n=== AI EXPLANATION: {sample_name.upper()} (ai_available={explanation['ai_available']}) ===")
        print(json.dumps(explanation, indent=2))