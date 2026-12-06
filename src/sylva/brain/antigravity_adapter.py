"""Primary AI Brain adapter using google-antigravity Python SDK with optional Gemini fallback."""

from __future__ import annotations

import logging
from pathlib import Path

from google.antigravity import Agent, Image, LocalAgentConfig
from google.antigravity.hooks.policy import allow, deny

from sylva.brain.base import (
    AnalysisRequest,
    AnalysisResult,
    BrainAdapter,
    build_system_instructions,
    build_user_prompt_text,
    parse_analysis_result,
    sanitize_analysis_result,
)

logger = logging.getLogger("sylva.brain.antigravity")


class AntigravityBrain:
    """Runs multimodal screen analysis through the local Antigravity Agent SDK."""

    def __init__(
        self,
        root_dir: Path,
        model: str = "gemini-2.5-flash",
        api_key: str = "",
        gcp_project: str = "",
        gcp_location: str = "us-central1",
        fallback: BrainAdapter | None = None,
    ) -> None:
        self.root_dir = root_dir
        self.model = model
        self.api_key = api_key
        self.gcp_project = gcp_project
        self.gcp_location = gcp_location
        self.fallback = fallback

    def _build_config(self, system_instructions: str) -> LocalAgentConfig:
        save_dir = self.root_dir / "data" / "memory" / "antigravity"
        save_dir.mkdir(parents=True, exist_ok=True)

        kwargs: dict = {
            "system_instructions": system_instructions,
            "workspaces": [str(self.root_dir)],
            "save_dir": str(save_dir),
            "model": self.model,
            "response_schema": AnalysisResult,
            # Restrict tool surface to read-only inspection; UI actions run via ActionExecutor.
            "policies": [deny("*"), allow("view_file"), allow("list_dir")],
        }
        if self.gcp_project:
            kwargs["vertex"] = True
            kwargs["project"] = self.gcp_project
            kwargs["location"] = self.gcp_location
        if self.api_key:
            kwargs["api_key"] = self.api_key
        return LocalAgentConfig(**kwargs)

    async def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        """Analyze active monitor capture + UIA context via Antigravity Agent SDK."""
        system_prompt = build_system_instructions(
            request.mode,
            request.max_actions,
            concise_direct_answer=request.concise_direct_answer,
            study_helper_enabled=request.study_helper_enabled,
        )
        user_text = build_user_prompt_text(request)
        contents: list = [user_text]
        if request.png_bytes:
            contents.append(
                Image(
                    data=request.png_bytes,
                    mime_type="image/png",
                    description=f"Active monitor screenshot ({request.image_width}x{request.image_height})",
                )
            )

        try:
            config = self._build_config(system_prompt)
            async with Agent(config) as agent:
                response = await agent.chat(contents)
                structured = await response.structured_output()
                if isinstance(structured, AnalysisResult):
                    return sanitize_analysis_result(structured)
                if isinstance(structured, dict):
                    return sanitize_analysis_result(AnalysisResult.model_validate(structured))
                raw_text = await response.text()
                return parse_analysis_result(raw_text)
        except Exception as exc:
            logger.warning("Antigravity SDK failed (%s); checking fallback.", exc)
            if self.fallback is not None:
                return await self.fallback.analyze(request)
            raise
