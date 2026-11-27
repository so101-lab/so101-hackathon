"""Model calls: plan (Hydrogen), blind guesses (Hydrogen), critique and rewrite (Carbon), and an optional score.

Gemini is the intended provider; any OpenAI-compatible endpoint (e.g. Neuralwatt) stands in without a Gemini key.

Each call is stateless. The planner sees only the typed goal: the keyboard is its only input.
The guessers see only the drawing. The scorer sees only the reference and the drawing.
Neither sees the prompt or the critique.
"""

import asyncio
import base64
import json
import os
import urllib.request

from pydantic import BaseModel, Field

from rsi.config import PROMPTS, load_prompt
from rsi.pen import rules

JPEG = "image/jpeg"


class PlanPoint(BaseModel):
    x: float
    y: float


class PlanStroke(BaseModel):
    points: list[PlanPoint]


class Plan(BaseModel):
    strokes: list[PlanStroke]


class Critique(BaseModel):
    failures: list[str] = Field(description="Physical failures seen on the page")
    revised_prompt: str


class Guess(BaseModel):
    guesses: list[str] = Field(min_length=1, max_length=3, description="Best guesses, most likely first")


class Score(BaseModel):
    likeness: int = Field(ge=1, le=10, description="How well the drawing shows the reference subject")
    line_quality: int = Field(ge=1, le=10, description="How clean the lines are, whatever the subject")
    reason: str


type Content = str | tuple[bytes, str]  # text, or image bytes with their MIME type


class GeminiProvider:
    def __init__(self, timeout_seconds: float) -> None:
        from google import genai
        from google.genai import types

        self.client = genai.Client(http_options=types.HttpOptions(timeout=round(timeout_seconds * 1000)))

    async def complete(self, model: str, system: str, contents: list[Content], schema: type[BaseModel]) -> str:
        from google.genai import types

        parts = [c if isinstance(c, str) else types.Part.from_bytes(data=c[0], mime_type=c[1]) for c in contents]
        response = await self.client.aio.models.generate_content(
            model=model,
            contents=parts,
            config=types.GenerateContentConfig(
                system_instruction=system, response_mime_type="application/json", response_schema=schema
            ),
        )
        return response.text

    async def picture(self, model: str, prompt: str) -> bytes:
        """A picture model's reply to a text prompt, as image bytes."""
        response = await self.client.aio.models.generate_content(model=model, contents=prompt)
        for part in response.candidates[0].content.parts:
            if part.inline_data and part.inline_data.data:
                return part.inline_data.data
        raise ValueError("The picture model's reply held no picture")


class OpenAIProvider:
    """Chat Completions at OPENAI_BASE_URL with OPENAI_API_KEY; the schema goes in the system prompt."""

    def __init__(self, timeout_seconds: float) -> None:
        self.url = os.environ["OPENAI_BASE_URL"].rstrip("/") + "/chat/completions"
        self.key = os.environ["OPENAI_API_KEY"]
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _part(content: Content) -> dict:
        if isinstance(content, str):
            return {"type": "text", "text": content}
        data, mime = content
        return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}

    def _post(self, body: dict) -> str:
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"}
        request = urllib.request.Request(self.url, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
            return json.load(response)["choices"][0]["message"]["content"]

    async def complete(self, model: str, system: str, contents: list[Content], schema: type[BaseModel]) -> str:
        schema_text = json.dumps(schema.model_json_schema())
        body = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": f"{system}\n\nReply with only a JSON object matching this JSON schema: {schema_text}",
                },
                {"role": "user", "content": [self._part(c) for c in contents]},
            ],
            "response_format": {"type": "json_object"},
        }
        return await asyncio.to_thread(self._post, body)

    async def picture(self, model: str, prompt: str) -> bytes:
        raise NotImplementedError(
            "The stand-in provider has no picture model. Use --provider gemini, or trace a file: rsi picture --from FILE"
        )


PROVIDERS = {"gemini": GeminiProvider, "openai": OpenAIProvider}


class Models:
    def __init__(self, config: dict, provider_name: str) -> None:
        self.timeout_seconds = config["models"]["timeout_seconds"]
        self.attempts = config["models"]["attempts"]
        self.provider = PROVIDERS[provider_name](self.timeout_seconds)
        self.models = config["models"][provider_name]
        drawing, loop = config["drawing"], config["loop"]
        self.max_strokes = loop["max_strokes"]
        pen = rules(drawing["marker_width_mm"])  # the planner and the critic are told what this pen can show
        area = {
            "width_mm": drawing["width_mm"],
            "height_mm": drawing["height_mm"],
            "max_strokes": loop["max_strokes"],
            "max_points": loop["max_points_per_stroke"],
        }
        self.prompts = {
            "plan": load_prompt("plan", **area, **pen),
            "refine": load_prompt("refine", **area, **pen),
            "picture": (PROMPTS / "picture.md").read_text(),  # filled in with the goal at each call
            "guess": load_prompt("guess"),
            "critique": load_prompt(
                loop["critic_prompt"],
                max_chars=loop["max_prompt_chars"],
                marker_width_mm=drawing["marker_width_mm"],
                min_feature_mm=pen["min_feature_mm"],
                typeable=config["typing"]["typeable"],
            ),
            "score": load_prompt("score"),
        }

    async def _json[T: BaseModel](
        self, role: str, model_key: str, contents: list[Content], schema: type[T]
    ) -> tuple[T, str]:
        """The parsed reply and its raw text.

        A call that times out, fails (network, rate limit) or does not fit the schema is made again,
        up to `models.attempts` times: one lost call should not cost a whole filmed take.
        """
        for attempt in range(1, self.attempts + 1):
            try:
                call = self.provider.complete(self.models[model_key], self.prompts[role], contents, schema)
                text = await asyncio.wait_for(call, self.timeout_seconds)
                return schema.model_validate_json(text), text
            except Exception as error:
                if attempt == self.attempts:
                    raise
                print(f"The {role} call failed ({type(error).__name__}: {error}). Trying again.", flush=True)
                await asyncio.sleep(2**attempt)
        raise AssertionError("unreachable")

    async def plan(self, goal: str) -> tuple[Plan, str]:
        return await self._json("plan", "planner", [goal], Plan)

    async def picture(self, goal: str) -> bytes:
        """Line art of the goal from the picture model, as image bytes. Made again if a call fails."""
        prompt = self.prompts["picture"].format(goal=goal, max_strokes=self.max_strokes)
        for attempt in range(1, self.attempts + 1):
            try:
                return await asyncio.wait_for(
                    self.provider.picture(self.models["illustrator"], prompt), self.timeout_seconds
                )
            except NotImplementedError:
                raise
            except Exception as error:
                if attempt == self.attempts:
                    raise
                print(f"The picture call failed ({type(error).__name__}: {error}). Trying again.", flush=True)
                await asyncio.sleep(2**attempt)
        raise AssertionError("unreachable")

    async def refine(self, sketch_jpeg: bytes, strokes: list, note: str = "") -> tuple[Plan, str]:
        """A person's sketch, redrawn cleanly as the same drawing. The planner model sees the picture and the strokes."""
        contents = [
            "The sketch:",
            (sketch_jpeg, JPEG),
            f"Its strokes, in drawing-area millimetres: {json.dumps(strokes)}",
            f"The person says it shows: {note}" if note else "The person did not say what it shows.",
        ]
        return await self._json("refine", "planner", contents, Plan)

    async def guess(self, photo_jpeg: bytes, votes: int) -> list[list[str]]:
        """What `votes` fresh viewers each think the page shows. They see the photo and nothing else."""
        replies = await asyncio.gather(
            *(self._json("guess", "guesser", ["Drawing:", (photo_jpeg, JPEG)], Guess) for _ in range(votes))
        )
        return [[guess.strip().lower() for guess in reply.guesses] for reply, _ in replies]

    async def critique(
        self, goal: str, intended_jpeg: bytes, photo_jpeg: bytes, guesses: list[list[str]], history: list[str]
    ) -> tuple[Critique, str]:
        contents = [
            f"The goal typed into the console: {goal}",
            "The planned strokes, rendered:",
            (intended_jpeg, JPEG),
            "Photo of what the arm actually drew:",
            (photo_jpeg, JPEG),
        ]
        if guesses:
            listed = "; ".join(f"viewer {i}: {', '.join(vote)}" for i, vote in enumerate(guesses, 1))
            contents.append(f"What fresh viewers, shown only the photo, guessed it shows, best guess first. {listed}")
        if history:
            contents.append("Earlier rounds, oldest first:\n" + "\n".join(history))
        return await self._json("critique", "critic", contents, Critique)

    async def score(self, reference: bytes, reference_mime: str, photo_jpeg: bytes) -> tuple[Score, str]:
        contents = ["Reference:", (reference, reference_mime), "Drawing:", (photo_jpeg, JPEG)]
        return await self._json("score", "scorer", contents, Score)
