"""Direct Gemini API fallback adapter using google-genai."""

from __future__ import annotations

from google import genai
from google.genai import types

from sylva.brain.base import (
    AnalysisRequest,
    AnalysisResult,
    build_system_instructions,
    build_user_prompt_text,
    parse_analysis_result,
)


class GeminiFallbackBrain:
    """Structured multimodal analysis via google-genai SDK."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key
        self.model = model
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY belum diisi di <REPO_ROOT>\\.env")
        if self._client is None:
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    async def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        """Run multimodal screen analysis using Gemini structured JSON output."""
        client = self._get_client()
        system_prompt = build_system_instructions(
            request.mode,
            request.max_actions,
            concise_direct_answer=request.concise_direct_answer,
            study_helper_enabled=request.study_helper_enabled,
        )
        user_text = build_user_prompt_text(request)

        contents: list = [user_text]
        if request.png_bytes:
            contents.insert(0, types.Part.from_bytes(data=request.png_bytes, mime_type="image/png"))

        response = await client.aio.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=AnalysisResult,
                temperature=0.2,
            ),
        )
        return parse_analysis_result(response.text or "")
