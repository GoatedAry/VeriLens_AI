"""Planner node: route text/URL/image inputs and run pre-claim MCP extraction."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.models.entities import ImageAnalysis, Investigation, Source
from app.schemas.common import InputType, ToolStatus
from app.services.jobs import append_event


def _record_event(ctx: GraphRuntimeContext, inv_id: str, stage: str, msg: str) -> None:
    with ctx.session_factory() as db:
        inv = db.get(Investigation, UUID(inv_id))
        if inv is not None:
            inv.stage = stage
            inv.version += 1
        append_event(
            db,
            investigation_id=UUID(inv_id),
            stage=stage,
            event_type="node_stage",
            safe_message=msg,
        )
        db.commit()


async def planner_node(
    state: InvestigationState, *, ctx: GraphRuntimeContext
) -> dict[str, Any]:
    """Inspect input, fetch URL or image forensics via MCP, and prepare normalized text."""
    inv_id = state["investigation_id"]
    input_type = state["input_type"]
    warnings = list(state.get("warnings", []))
    errors = list(state.get("errors", []))
    _record_event(ctx, inv_id, "planner", f"Planner routing {input_type} investigation.")

    normalized_text = str(state.get("normalized_text") or "").strip()
    safe_source_ref = state.get("safe_source_ref")
    image_assessment = state.get("image_assessment")
    routes = [input_type]

    if input_type == InputType.URL.value and state.get("input_ref") and not normalized_text:
        res = await ctx.toolkit.call_tool(
            "web_research", "fetch_article", {"url": state["input_ref"]}
        )
        if res.status == ToolStatus.OK and res.data.get("text"):
            normalized_text = str(res.data["text"]).strip()
            safe_source_ref = str(res.data.get("canonical_url") or state["input_ref"])
            with ctx.session_factory() as db:
                db.add(
                    Source(
                        investigation_id=UUID(inv_id),
                        title=str(res.data.get("title") or safe_source_ref),
                        canonical_url=safe_source_ref,
                        publisher=res.data.get("publisher"),
                        author=res.data.get("author"),
                        origin_group=str(res.data.get("origin_group") or "submitted-url"),
                        content_hash=str(
                            res.data.get("content_hash")
                            or hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
                        ),
                        fetch_status="ok",
                    )
                )
                db.commit()
        else:
            err_msg = res.error.message if res.error else "URL fetch returned no extractable text."
            errors.append(f"URL extraction failed: {err_msg}")
            warnings.append("Unable to retrieve article text from submitted URL.")
            return {
                "stage": "planner",
                "normalized_text": "",
                "safe_source_ref": safe_source_ref,
                "requested_routes": routes,
                "errors": errors,
                "warnings": warnings,
                "next_route": "report",
            }

    if input_type == InputType.IMAGE.value and state.get("image_id") and image_assessment is None:
        image_id = str(state["image_id"])
        meta_res = await ctx.toolkit.call_tool(
            "image_forensics", "extract_image_metadata", {"image_id": image_id}
        )
        ocr_res = await ctx.toolkit.call_tool(
            "image_forensics", "extract_image_text", {"image_id": image_id}
        )
        synth_res = await ctx.toolkit.call_tool(
            "image_forensics", "detect_synthetic_image", {"image_id": image_id}
        )
        hash_res = await ctx.toolkit.call_tool(
            "image_forensics", "find_similar_images", {"image_id": image_id, "limit": 5}
        )

        ocr_text = (
            str(ocr_res.data.get("text") or "").strip()
            if ocr_res.status == ToolStatus.OK
            else ""
        )
        img_limitations = [
            "Image metadata may be absent or altered; perceptual hashing covers "
            "authorized index only."
        ]
        if ocr_res.status != ToolStatus.OK:
            img_limitations.append(
                ocr_res.error.message if ocr_res.error else "OCR did not extract text."
            )
        if synth_res.status == ToolStatus.OK and synth_res.data.get("status") == "not_evaluated":
            img_limitations.extend(synth_res.data.get("limitations", []))

        hash_matches = (
            list(hash_res.data.get("matches", []))
            if hash_res.status == ToolStatus.OK
            else []
        )
        meta_summary = dict(meta_res.data) if meta_res.status == ToolStatus.OK else {}
        signals = {
            "phash": hash_res.data.get("phash") if hash_res.status == ToolStatus.OK else None,
            "ocr_confidence": (
                ocr_res.data.get("confidence") if ocr_res.status == ToolStatus.OK else None
            ),
        }
        classifier_status = (
            str(synth_res.data.get("status") or "not_evaluated")
            if synth_res.status == ToolStatus.OK
            else "unavailable"
        )

        with ctx.session_factory() as db:
            existing = db.scalar(
                select(ImageAnalysis).where(ImageAnalysis.investigation_id == UUID(inv_id))
            )
            if existing is None:
                db.add(
                    ImageAnalysis(
                        investigation_id=UUID(inv_id),
                        upload_id=UUID(image_id),
                        metadata_summary=meta_summary,
                        ocr_text=ocr_text or None,
                        hash_matches=hash_matches,
                        classifier_status=classifier_status,
                        signals=signals,
                        limitations=img_limitations,
                    )
                )
                db.commit()

        image_assessment = {
            "upload_id": image_id,
            "metadata_summary": meta_summary,
            "ocr_text": ocr_text,
            "hash_matches": hash_matches,
            "classifier_status": classifier_status,
            "signals": signals,
            "limitations": img_limitations,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        combined_parts = [p for p in [normalized_text, ocr_text] if p]
        normalized_text = "\n".join(combined_parts).strip()

    return {
        "stage": "planner",
        "normalized_text": normalized_text,
        "safe_source_ref": safe_source_ref,
        "requested_routes": routes,
        "image_assessment": image_assessment,
        "errors": errors,
        "warnings": warnings,
        "next_route": "claim_extraction",
    }
