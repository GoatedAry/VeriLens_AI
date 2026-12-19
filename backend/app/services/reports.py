"""Escaped HTML / local PDF report rendering and investigation artifact purging."""

from __future__ import annotations

import html
import io
import logging
from pathlib import Path
from typing import Any
from uuid import UUID
from xml.sax.saxutils import escape as xml_escape

import chromadb
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy import text

from app.config import Settings
from app.db import get_engine

logger = logging.getLogger(__name__)


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def render_report_html(report: dict[str, Any]) -> str:
    """Render a self-contained, XSS-escaped HTML report strictly from persisted report JSON."""
    watermark = report.get("demo_watermark")
    banner_html = (
        f'<div class="demo-banner">{_esc(watermark)}</div>' if watermark else ""
    )

    claims_blocks: list[str] = []
    for entry in report.get("claims", []):
        claim = entry.get("claim", {})
        verdict = entry.get("verdict") or {}
        evidence_list = entry.get("evidence", [])
        ev_items = "".join(
            f"<li><strong>{_esc(ev.get('title'))}</strong> "
            f"({_esc(ev.get('origin_group'))}, {_esc(ev.get('locator'))}): "
            f"<blockquote>{_esc(ev.get('passage'))}</blockquote>"
            + (
                f'<a href="{_esc(ev.get("canonical_url"))}" target="_blank" '
                f'rel="noopener noreferrer">{_esc(ev.get("canonical_url"))}</a>'
                if ev.get("canonical_url")
                else ""
            )
            + "</li>"
            for ev in evidence_list
        )
        lims = "".join(f"<li>{_esc(lim)}</li>" for lim in verdict.get("limitations", []))
        claims_blocks.append(
            f"""
            <section class="card">
              <h3>Claim #{_esc(claim.get('ordinal'))}: {_esc(claim.get('normalized_claim'))}</h3>
              <p><strong>Verdict:</strong>
                <span class="badge">{_esc(verdict.get('label', 'pending'))}</span></p>
              <p><strong>Rationale:</strong> {_esc(verdict.get('rationale', ''))}</p>
              {f'<h4>Limitations</h4><ul>{lims}</ul>' if lims else ''}
              <h4>Cited Evidence ({len(evidence_list)})</h4>
              <ul>{ev_items or '<li>No cited evidence passages.</li>'}</ul>
            </section>
            """
        )

    img = report.get("image_analysis")
    img_html = ""
    if isinstance(img, dict):
        img_lims = "".join(f"<li>{_esc(x)}</li>" for x in img.get("limitations", []))
        img_html = f"""
        <section class="card">
          <h2>Image Forensics Assessment</h2>
          <p><strong>Classifier Status:</strong> {_esc(img.get('classifier_status'))}</p>
          <p><strong>OCR Text:</strong> {_esc(img.get('ocr_text') or 'None extracted')}</p>
          <p><strong>Indexed Hash Matches:</strong> {len(img.get('hash_matches') or [])}</p>
          {f'<ul>{img_lims}</ul>' if img_lims else ''}
        </section>
        """

    methodology = "".join(f"<li>{_esc(m)}</li>" for m in report.get("methodology", []))
    limitations = "".join(f"<li>{_esc(lim)}</li>" for lim in report.get("limitations", []))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>VeriLens AI Investigation Report — {_esc(report.get('investigation_id'))}</title>
  <style>
    body {{
      font-family: system-ui, -apple-system, sans-serif; color: #0f172a;
      max-width: 900px; margin: 2rem auto; padding: 0 1rem; line-height: 1.5;
    }}
    .demo-banner {{
      background: #fef3c7; border: 1px solid #f59e0b; padding: 0.75rem 1rem;
      font-weight: 700; margin-bottom: 1.5rem; border-radius: 6px;
    }}
    .card {{
      border: 1px solid #cbd5e1; border-radius: 8px;
      padding: 1rem 1.25rem; margin-bottom: 1rem; background: #ffffff;
    }}
    .badge {{
      display: inline-block; background: #e2e8f0;
      padding: 0.15rem 0.5rem; border-radius: 4px; font-weight: 600;
    }}
    blockquote {{
      background: #f8fafc; border-left: 3px solid #0f766e;
      margin: 0.4rem 0; padding: 0.4rem 0.75rem;
    }}
  </style>
</head>
<body>
  {banner_html}
  <h1>VeriLens AI Investigation Report</h1>
  <p><strong>Investigation ID:</strong> {_esc(report.get('investigation_id'))}
     | <strong>Version:</strong> {_esc(report.get('version'))}
     | <strong>Generated:</strong> {_esc(report.get('generated_at'))}</p>
  <p><strong>Input Type:</strong> {_esc(report.get('input_type'))}
     | <strong>Report SHA-256:</strong> <code>{_esc(report.get('sha256'))}</code></p>
  <section class="card">
    <h2>Input Summary</h2>
    <p>{_esc(report.get('input_summary'))}</p>
  </section>
  {''.join(claims_blocks) or '<p>No textual claims extracted.</p>'}
  {img_html}
  <section class="card">
    <h2>Methodology &amp; Limitations</h2>
    <h3>Methodology</h3><ul>{methodology}</ul>
    <h3>Limitations</h3><ul>{limitations}</ul>
  </section>
</body>
</html>"""


def render_report_pdf(report: dict[str, Any]) -> bytes:
    """Render a local PDF report via ReportLab without fetching any remote assets."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, title="VeriLens AI Report")
    styles = getSampleStyleSheet()
    story: list[Any] = []

    if report.get("demo_watermark"):
        warn_style = styles["Heading4"]
        warn_style.textColor = colors.HexColor("#92400e")
        story.append(Paragraph(xml_escape(str(report["demo_watermark"])), warn_style))
        story.append(Spacer(1, 8))

    story.append(Paragraph("VeriLens AI Investigation Report", styles["Title"]))
    story.append(
        Paragraph(
            xml_escape(
                f"Investigation: {report.get('investigation_id')} | "
                f"Version: {report.get('version')} | Generated: {report.get('generated_at')}"
            ),
            styles["Normal"],
        )
    )
    story.append(
        Paragraph(xml_escape(f"SHA-256: {report.get('sha256')}"), styles["Code"])
    )
    story.append(Spacer(1, 12))
    story.append(Paragraph("Input Summary", styles["Heading2"]))
    story.append(Paragraph(xml_escape(str(report.get("input_summary") or "")), styles["Normal"]))
    story.append(Spacer(1, 12))

    for entry in report.get("claims", []):
        claim = entry.get("claim", {})
        verdict = entry.get("verdict") or {}
        story.append(
            Paragraph(
                xml_escape(
                    f"Claim #{claim.get('ordinal')}: {claim.get('normalized_claim', '')}"
                ),
                styles["Heading3"],
            )
        )
        story.append(
            Paragraph(
                xml_escape(
                    f"Verdict: {verdict.get('label', 'pending')} — {verdict.get('rationale', '')}"
                ),
                styles["Normal"],
            )
        )
        for ev in entry.get("evidence", []):
            story.append(
                Paragraph(
                    xml_escape(
                        f"• [{ev.get('origin_group', '')}] {ev.get('title', '')} "
                        f"({ev.get('locator', '')}): {str(ev.get('passage', ''))[:300]}"
                    ),
                    styles["BodyText"],
                )
            )
        story.append(Spacer(1, 8))

    img = report.get("image_analysis")
    if isinstance(img, dict):
        story.append(Paragraph("Image Forensics Assessment", styles["Heading2"]))
        story.append(
            Paragraph(
                xml_escape(
                    f"Classifier: {img.get('classifier_status')} | "
                    f"OCR: {img.get('ocr_text') or 'None extracted'}"
                ),
                styles["Normal"],
            )
        )
        story.append(Spacer(1, 8))

    story.append(Paragraph("Limitations", styles["Heading2"]))
    for lim in report.get("limitations", []):
        story.append(Paragraph(xml_escape(f"• {lim}"), styles["Normal"]))

    doc.build(story)
    return buf.getvalue()


def purge_investigation_artifacts(investigation_id: UUID, settings: Settings) -> None:
    """Purge derived Chroma vector collection and LangGraph checkpoint rows for an investigation."""
    col_name = f"inv_{investigation_id.hex}"
    try:
        if settings.chroma_mode == "http" and settings.chroma_endpoint:
            host_port = settings.chroma_endpoint.replace("http://", "").replace("https://", "")
            host, _, port_str = host_port.partition(":")
            client = chromadb.HttpClient(host=host, port=int(port_str or 8000))
        else:
            chroma_dir = Path(settings.local_chroma_dir).resolve()
            if chroma_dir.exists():
                client = chromadb.PersistentClient(path=str(chroma_dir))
            else:
                client = None  # type: ignore[assignment]
        if client is not None:
            existing = [c.name for c in client.list_collections()]
            if col_name in existing:
                client.delete_collection(name=col_name)
    except Exception as exc:
        logger.warning("Chroma purge warning for %s: %s", investigation_id, exc)

    thread_id = f"inv:{investigation_id}"
    try:
        engine = get_engine(settings)
        with engine.begin() as conn:
            for tbl in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                exists = conn.execute(
                    text("SELECT to_regclass(:tbl)"), {"tbl": f"public.{tbl}"}
                ).scalar()
                if exists:
                    conn.execute(
                        text(f"DELETE FROM {tbl} WHERE thread_id = :tid"),  # noqa: S608
                        {"tid": thread_id},
                    )
    except Exception as exc:
        logger.warning("Checkpoint purge warning for %s: %s", investigation_id, exc)
