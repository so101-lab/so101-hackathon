"""RUA's agent_quickstart plus a `perceive` tool backed by the GPU perception server.

Same CLI as agent_quickstart.py; run it with the RUA examples venv, from outside vendor/rua:
  vendor/rua/examples/python/.venv/bin/python perception/perceive_agent.py \
    "Pick up the mug" --camera laptop --provider openai --max-turns 15
PERCEPTION_URL (env or .env) points at the server; default http://127.0.0.1:8800.
"""

import asyncio
import json
import os
import sys
import urllib.request
from base64 import b64decode
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vendor/rua/examples/python"))
import agent_quickstart  # noqa: E402
from hebbian_rua import RobotToolCall, RobotToolResult, RobotToolSpec  # noqa: E402
from hebbian_rua.client.llm.robot_tools import CallWrapper  # noqa: E402
from hebbian_rua.client.station_client import CameraUnavailable  # noqa: E402
from time_call import multipart  # noqa: E402

DEFAULT_PERCEPTION_URL = "http://127.0.0.1:8800"
PERCEPTION_TIMEOUT_SECONDS = 60
PERCEIVE_DESCRIPTION = (
    "Find where to grasp an object. Sends the named camera's current frame and the task to a GPU grasp "
    "model (2-4 s). Returns the grasp point and the object's mask bounding box in image pixels, plus the "
    "frame with the object tinted green and the grasp point circled red. It always answers, even when the "
    "object is absent: check the overlay before trusting it. Pixels are not base-frame coordinates: use the "
    "overlay with the camera images to aim the gripper. Call alone."
)


class PerceiveArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    camera: str
    task: str


def post_perceive(jpeg: bytes, task: str) -> dict:
    body, content_type = multipart(jpeg, "frame.jpg", task)
    url = os.environ.get("PERCEPTION_URL") or DEFAULT_PERCEPTION_URL
    request = urllib.request.Request(f"{url}/perceive", data=body, headers={"Content-Type": content_type})
    with urllib.request.urlopen(request, timeout=PERCEPTION_TIMEOUT_SECONDS) as response:
        return json.load(response)


def error_results(calls: Sequence[RobotToolCall], message: str) -> list[RobotToolResult]:
    return [RobotToolResult(call, message, is_error=True, data=message) for call in calls]


class PerceptionRobotTools(agent_quickstart.AgentRobotTools):
    @property
    def tools(self) -> list[RobotToolSpec]:
        if not self.cameras:
            return super().tools
        schema = PerceiveArguments.model_json_schema()
        # Name the leased cameras so the model cannot invent one.
        schema["properties"]["camera"]["enum"] = self.cameras
        return [*super().tools, RobotToolSpec("perceive", PERCEIVE_DESCRIPTION, schema)]

    async def execute(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None = None,
        *,
        expected_revision: int | None = None,
        expected_revisions: Mapping[str, int] | None = None,
    ) -> list[RobotToolResult]:
        if not any(call.name == "perceive" for call in calls):
            return await super().execute(
                calls, wrap, expected_revision=expected_revision, expected_revisions=expected_revisions
            )
        if len(calls) != 1:
            return error_results(calls, "Call perceive alone; this batch was not executed.")
        return [await self.perceive(calls[0])]

    async def perceive(self, call: RobotToolCall) -> RobotToolResult:
        try:
            arguments = PerceiveArguments.model_validate(call.arguments)
            frame = await self.station.camera_jpeg(arguments.camera)
            answer = await asyncio.to_thread(post_perceive, frame.jpeg, arguments.task)
        except (ValueError, OSError, CameraUnavailable) as error:
            return error_results([call], f"Perception failed: {error}")[0]
        overlay = answer.pop("overlay_jpeg_base64", None)
        if answer.get("mask"):
            answer["mask"].pop("png_base64", None)
        if overlay is None:
            return error_results([call], f"No grasp point found: {answer['grasp_text']}")[0]
        return RobotToolResult(
            call,
            json.dumps(answer),
            is_error=False,
            data=answer,
            cameras={f"{arguments.camera} perception": b64decode(overlay)},
        )


# run_task builds the tools from this module global, so the swap reaches every provider path.
agent_quickstart.AgentRobotTools = PerceptionRobotTools

if __name__ == "__main__":
    agent_quickstart.command_line()
