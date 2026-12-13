import json
import os
import re
import subprocess
from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from urllib.parse import quote

from fastapi import HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from minio.error import S3Error
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.material import Material
from app.models.note import Note
from app.repositories.material_image_repository import MaterialImageRepository
from app.services.storage_service import StorageService

_TEMPLATE = Path(__file__).with_suffix(".html")
_IMAGE_PATH = re.compile(r"/api/v1/materials/[0-9a-f-]+/images/(\d+)\b", re.IGNORECASE)
_IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/bmp", "image/webp"}
_RENDER_SLOTS = BoundedSemaphore(2)


def render_note_pdf(
    title: str, markdown: str, images: dict[int, tuple[bytes, str]],
) -> bytes:
    payload = json.dumps({
        "title": title,
        "markdown": markdown,
        "images": {
            order: f"data:{mime};base64,{b64encode(data).decode('ascii')}"
            for order, (data, mime) in images.items()
            if mime in _IMAGE_TYPES
        },
    }).replace("<", "\\u003c")

    with TemporaryDirectory(prefix="lectureai-pdf-") as directory:
        work = Path(directory)
        document = work / "note.html"
        output = work / "note.pdf"
        document.write_text(
            _TEMPLATE.read_text(encoding="utf-8").replace("__NOTE_DATA__", payload),
            encoding="utf-8",
        )
        subprocess.run(
            [
                "chromium", "--headless", "--no-sandbox", "--disable-dev-shm-usage",
                "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND",
                "--allow-file-access-from-files", "--no-pdf-header-footer",
                f"--user-data-dir={work / 'browser'}", f"--print-to-pdf={output}",
                document.as_uri(),
            ],
            env={key: os.environ[key] for key in ("HOME", "LANG", "PATH") if key in os.environ},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=True,
        )
        return output.read_bytes()


def _render_from_storage(
    title: str, markdown: str, keys: dict[int, str], storage: StorageService,
) -> bytes:
    if not _RENDER_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "PDF export is busy")
    try:
        images = {}
        for order, key in keys.items():
            try:
                images[order] = storage.get_object(key)
            except S3Error as error:
                if error.code not in {"NoSuchKey", "NoSuchObject"}:
                    raise
        return render_note_pdf(title, markdown, images)
    except (OSError, S3Error, subprocess.SubprocessError) as error:
        raise HTTPException(503, "PDF export is unavailable") from error
    finally:
        _RENDER_SLOTS.release()


async def note_pdf_response(
    material: Material, note: Note, session: AsyncSession, storage: StorageService,
) -> Response:
    orders = {int(order) for order in _IMAGE_PATH.findall(note.content) if len(order) <= 9}
    keys = {}
    if orders:
        items = await MaterialImageRepository(session).list_by_material(material.id)
        keys = {item.order: item.s3_key for item in items if item.order in orders}
    title = Path(material.original_filename).stem or "Конспект"
    pdf = await run_in_threadpool(_render_from_storage, title, note.content, keys, storage)
    filename = quote(f"{title}.pdf", safe="")
    return Response(
        pdf, media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f"attachment; filename=notes.pdf; filename*=UTF-8''{filename}",
        },
    )
