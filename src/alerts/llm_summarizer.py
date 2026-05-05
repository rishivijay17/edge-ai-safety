"""Gemini LLM incident summarizer — severity classification + recommended actions."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime

import google.generativeai as genai
from dotenv import load_dotenv

load_dotenv()

_configured = False


def _configure():
    global _configured
    if _configured:
        return
    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key:
        print("[LLM] WARNING: GEMINI_API_KEY not set — summaries disabled")
        return
    genai.configure(api_key=api_key)
    _configured = True


async def generate_summary(
    track_id: int | None,
    violation_types: list[str],
    risk_score: float,
    timestamp: datetime,
    zone_name: str = "Restricted Zone A",
) -> str | None:
    _configure()
    if not _configured:
        return None

    enabled = os.getenv("ENABLE_LLM_SUMMARIES", "true").lower()
    if enabled != "true":
        return None

    violation_map = {
        "no_helmet":       "not wearing required head protection (hardhat)",
        "no_vest":         "not wearing a high-visibility safety vest",
        "restricted_zone": f"entered {zone_name} without authorization",
        "unsafe_posture":  "observed in unsafe ergonomic posture (back bend >45°)",
        "fall_detected":   "detected in a potential fall or collapse",
    }

    descriptions = [violation_map.get(v, v.replace("_", " ")) for v in violation_types]
    worker_label = f"Worker #{track_id}" if track_id is not None else "An unidentified worker"
    time_str = timestamp.strftime("%H:%M:%S")
    violation_str = " and ".join(descriptions) if descriptions else "a safety violation"

    if risk_score >= 70:
        severity = "HIGH"
    elif risk_score >= 40:
        severity = "MEDIUM"
    else:
        severity = "LOW"

    prompt = f"""You are an industrial safety AI generating a formal incident report entry.
Write exactly 2 sentences. No bullet points, no headers, no preamble.

Sentence 1: State the severity level ({severity}), worker ID, what violation occurred, and the risk score.
Sentence 2: Give a specific recommended action for the supervisor based on the violation type.

Incident:
- Worker: {worker_label}
- Time: {time_str}
- Violation: {violation_str}
- Risk Score: {risk_score:.0f}/100
- Severity: {severity}

Write only the 2 sentences, nothing else."""

    try:
        model = genai.GenerativeModel("gemini-2.0-flash")

        def _call():
            response = model.generate_content(
                prompt,
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=120,
                    temperature=0.3,
                ),
            )
            return response.text.strip()

        loop = asyncio.get_event_loop()
        summary = await loop.run_in_executor(None, _call)
        print(f"[LLM] Generated summary for {worker_label}: {summary[:80]}...")
        return summary

    except Exception as e:
        print(f"[LLM] Error generating summary: {e}")
        return None