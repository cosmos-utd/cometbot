import json
import os
import re
from datetime import date
from functools import lru_cache

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="CometBot AI")

MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")
REGION = os.environ.get("AWS_REGION", "us-east-2")
# Cost guard rather than a context limit: Nova Lite handles far more, but a huge syllabus
# costs money and rarely extracts better.
MAX_SYLLABUS_CHARS = int(os.environ.get("MAX_SYLLABUS_CHARS", 20_000))

VALID_TYPES = {"assignment", "quiz", "test", "exam", "final", "other"}

PROMPT = """You are a syllabus deadline parser. Today's date is {today}. From the syllabus text below, extract every assignment, quiz, test, exam, and final that has a concrete due date. If a date has no year, use the year that places it in the term the syllabus describes (or the current/upcoming term relative to today). Return ONLY a JSON array with no other text. Each element must be exactly: {{"title": "...", "type": "assignment|quiz|test|exam|final|other", "date": "YYYY-MM-DD"}}. If a due date is missing or unclear, skip it. If nothing is found, return [].

SYLLABUS:
{syllabus}"""


class ExtractRequest(BaseModel):
    syllabus: str
    guild_id: str | None = None
    today: date | None = None


class ExtractItem(BaseModel):
    title: str
    type: str
    date: str


class ExtractResponse(BaseModel):
    items: list[ExtractItem]


class ModelDeadline(BaseModel):
    title: str
    type: str
    date: str


class ExtractionError(Exception):
    pass


@lru_cache(maxsize=1)
def _client():
    # Credentials come from the default AWS chain (EC2 instance role in prod).
    return boto3.client("bedrock-runtime", region_name=REGION)


def call_model(syllabus: str, today: date) -> list[ModelDeadline]:
    # Converse adapts the request to the model family, so swapping BEDROCK_MODEL_ID
    # (Nova, Claude, ...) doesn't require touching the payload format.
    try:
        response = _client().converse(
            modelId=MODEL_ID,
            messages=[
                {
                    "role": "user",
                    "content": [{"text": PROMPT.format(today=today.isoformat(), syllabus=syllabus)}],
                }
            ],
            inferenceConfig={"maxTokens": 3000, "temperature": 0.0},
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "error")
        message = exc.response.get("Error", {}).get("Message", "")
        detail = f"Bedrock returned {code}"
        if message:
            detail += f": {message}"
        raise ExtractionError(detail) from exc
    except (BotoCoreError, ValueError) as exc:
        raise ExtractionError("could not reach Bedrock") from exc

    if response.get("stopReason") == "max_tokens":
        raise ExtractionError("the syllabus has too many deadlines to extract in one pass")

    blocks = response.get("output", {}).get("message", {}).get("content", [])
    text = "".join(block.get("text", "") for block in blocks)
    return parse_output(text)


def parse_output(text: str) -> list[ModelDeadline]:
    """Models here have no strict JSON mode: pull the first JSON array out of the reply."""
    clean = text.strip()
    clean = re.sub(r"^```(?:json)?\s*", "", clean)
    clean = re.sub(r"\s*```$", "", clean)
    try:
        data = json.loads(clean)
    except json.JSONDecodeError:
        match = re.search(r"\[.*\]", clean, re.DOTALL)
        if not match:
            raise ExtractionError("the model's reply wasn't a JSON list of deadlines")
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise ExtractionError("the model's reply wasn't a JSON list of deadlines") from exc

    if not isinstance(data, list):
        raise ExtractionError("the model's reply wasn't a JSON list of deadlines")

    deadlines = []
    for entry in data:
        if isinstance(entry, dict):
            deadlines.append(
                ModelDeadline(
                    title=str(entry.get("title", "")),
                    type=str(entry.get("type", "")),
                    date=str(entry.get("date", "")).strip(),
                )
            )
    return deadlines


def normalize(deadlines: list[ModelDeadline]) -> list[ExtractItem]:
    items: list[ExtractItem] = []
    seen: set[tuple[str, str]] = set()
    for d in deadlines:
        title = d.title.strip()
        if not title or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.date):
            continue
        try:
            date.fromisoformat(d.date)
        except ValueError:
            continue
        key = (title.lower(), d.date)
        if key in seen:
            continue
        seen.add(key)
        kind = d.type.strip().lower()
        items.append(ExtractItem(title=title, type=kind if kind in VALID_TYPES else "other", date=d.date))
    return items


@app.post("/extract", response_model=ExtractResponse)
def extract(req: ExtractRequest):
    syllabus = req.syllabus.strip()
    if not syllabus:
        raise HTTPException(status_code=400, detail="syllabus is required")
    if len(syllabus) > MAX_SYLLABUS_CHARS:
        raise HTTPException(
            status_code=413,
            detail=f"syllabus is {len(syllabus)} characters; the limit is {MAX_SYLLABUS_CHARS}",
        )

    try:
        deadlines = call_model(syllabus, req.today or date.today())
    except ExtractionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return ExtractResponse(items=normalize(deadlines))


@app.get("/health")
def health():
    return {"status": "up"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("AI_PORT", 8000)))
