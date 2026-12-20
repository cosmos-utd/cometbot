import asyncio
import logging
from io import BytesIO

import pdfplumber

from ai import extract
from data import store
from settings import config

log = logging.getLogger(__name__)


def extract_text(filename: str, content_type: str | None, data: bytes) -> str:
    if len(data) > config.MAX_FILE_BYTES:
        raise ValueError("file is larger than 10 MB")
    name = (filename or "").lower()
    kind = (content_type or "").lower()
    if name.endswith(".pdf") or kind.startswith("application/pdf"):
        try:
            with pdfplumber.open(BytesIO(data)) as pdf:
                text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        except Exception as e:
            raise ValueError(f"could not read the PDF: {e}") from e
    elif name.endswith((".txt", ".md")) or kind.startswith("text/"):
        text = data.decode("utf-8", errors="replace")
    else:
        raise ValueError("unsupported file type; upload a .pdf or .txt syllabus")
    text = text.strip()
    if not text:
        raise ValueError("no text found in the file (scanned PDFs without a text layer aren't supported)")
    return text


async def set_syllabus(guild_id: str, content: str) -> list[dict]:
    text = (content or "").strip()
    if not text:
        raise ValueError("syllabus content is required")
    if len(text) > config.MAX_SYLLABUS_CHARS:
        raise ValueError(f"syllabus is {len(text)} characters; the limit is {config.MAX_SYLLABUS_CHARS}")
    items = await asyncio.to_thread(extract.extract_deadlines, text, config.today())
    deadlines = store.save_syllabus_and_replace(guild_id, text, items)
    log.info("Saved syllabus + %d deadlines for guild %s", len(deadlines), guild_id)
    return deadlines


async def set_syllabus_from_file(guild_id: str, filename: str, content_type: str | None, data: bytes) -> list[dict]:
    text = await asyncio.to_thread(extract_text, filename, content_type, data)
    return await set_syllabus(guild_id, text)


async def rescan(guild_id: str) -> list[dict]:
    content = store.get_syllabus(guild_id)
    items = await asyncio.to_thread(extract.extract_deadlines, content, config.today())
    deadlines = store.replace_ai_deadlines(guild_id, items)
    log.info("Rescanned %d deadlines for guild %s", len(deadlines), guild_id)
    return deadlines
