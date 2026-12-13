import re
import time
from uuid import UUID

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.material import Material, MaterialStatus
from app.models.material_image import MaterialImage
from app.models.note import Note
from app.repositories.material_image_repository import MaterialImageRepository
from app.repositories.material_repository import MaterialRepository
from app.repositories.note_repository import NoteRepository
from app.services.content_parts import image_url_part, pdf_file_part
from app.services.llm.openai_client import OpenAICompatibleClient
from app.services.prompts import NOTES_SYSTEM, NOTES_USER
from app.services.storage_service import StorageService
from app.services.text_extractor import extract_images, extract_text

_IMAGE_N_RE = re.compile(r"\[IMAGE_(\d+)\]")
_MATH_INLINE_RE = re.compile(r"\\\((.+?)\\\)", re.DOTALL)
_MATH_BLOCK_RE = re.compile(r"\\\[(.+?)\\\]", re.DOTALL)
_DEEPSEEK_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
_DEEPSEEK_INLINE_IMAGE_BUDGET = 30 * 1024 * 1024


class NotesService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._note_repo = NoteRepository(session)
        self._material_repo = MaterialRepository(session)
        self._image_repo = MaterialImageRepository(session)
        self._storage = StorageService()
        self._llm = OpenAICompatibleClient()

    async def generate(self, material_id: UUID) -> Note:
        material = await self._material_repo.get_by_id(material_id)
        if material is None:
            raise ValueError(f"Material {material_id} not found")

        existing = await self._note_repo.get_by_material(material_id)
        if existing is not None:
            return existing

        material.status = MaterialStatus.processing
        await self._session.flush()

        try:
            file_data = await self._download(material)

            images = extract_images(file_data, material.content_type)

            # Regeneration must be idempotent: drop previous images first.
            await self._image_repo.delete_by_material(material_id)
            await run_in_threadpool(
                self._storage.delete_prefix, f"images/{material_id}/"
            )

            for i, (data, mime) in enumerate(images, start=1):
                s3_key = await run_in_threadpool(
                    self._storage.upload_image, data, str(material_id), i, mime
                )
                row = MaterialImage(
                    material_id=material_id,
                    user_id=material.user_id,
                    order=i,
                    s3_key=s3_key,
                    mime_type=mime,
                )
                self._session.add(row)
            await self._session.flush()

            t0 = time.monotonic()
            image_count = len(images)
            if self._llm.uses_files_api:
                text = ""
                file_parts = [
                    await self._llm.upload_document(
                        material.original_filename, file_data, material.content_type
                    ),
                    *_labeled_deepseek_images(images),
                ]
                images_note = (
                    "Only use [IMAGE_N] placeholders explicitly labeled as attachments "
                    "in this request. The document may include other illustrations. "
                    "Describe those in words where relevant without inventing image labels."
                )
            elif material.content_type == "application/pdf":
                text = ""
                file_parts = [pdf_file_part(material.original_filename, file_data)]
            else:
                text = extract_text(file_data, material.content_type)
                if not text.strip():
                    raise ValueError("No text could be extracted from the file")
                file_parts = [
                    image_url_part(data, mime)
                    for data, mime in images[: settings.max_images_per_request]
                ]

            if not self._llm.uses_files_api:
                images_note = (
                    f"The source contains {image_count} image(s), numbered [IMAGE_1]"
                    + (f" to [IMAGE_{image_count}]" if image_count > 1 else "")
                    + " in document order. Embed each as instructed."
                    if image_count
                    else ""
                )
            content = await self._llm.complete(
                system=NOTES_SYSTEM,
                user=NOTES_USER.format(text=text[:12000], images_note=images_note),
                file_parts=file_parts,
            )
            elapsed_ms = int((time.monotonic() - t0) * 1000)

            content = _normalize_math(_substitute_images(content, material_id, len(images)))

            note = Note(
                material_id=material_id,
                user_id=material.user_id,
                content=content,
                llm_model=self._llm.model,
                generation_time_ms=elapsed_ms,
            )
            await self._note_repo.save(note)
            material.status = MaterialStatus.done
            await self._session.commit()
            return note

        except Exception:
            await self._session.rollback()
            await run_in_threadpool(
                self._storage.delete_prefix, f"images/{material_id}/"
            )
            await self._image_repo.delete_by_material(material_id)
            failed_material = await self._material_repo.get_by_id(material_id)
            if failed_material is not None:
                failed_material.status = MaterialStatus.failed
            await self._session.commit()
            raise

    async def _download(self, material: Material) -> bytes:
        data, _ = await run_in_threadpool(self._storage.get_object, material.s3_key)
        return data


def _labeled_deepseek_images(images: list[tuple[bytes, str]]) -> list[dict]:
    parts = []
    remaining = _DEEPSEEK_INLINE_IMAGE_BUDGET
    for number, (data, mime) in enumerate(images[: settings.max_images_per_request], start=1):
        if mime not in _DEEPSEEK_IMAGE_TYPES or len(data) > remaining:
            continue
        parts.append({"type": "text", "text": f"Attachment label for the following image: [IMAGE_{number}]"})
        parts.append(image_url_part(data, mime))
        remaining -= len(data)
    return parts


def _normalize_math(content: str) -> str:
    """Convert \\(..\\)/\\[..\\] LaTeX delimiters to $../$$..$ for the frontend renderer."""
    content = _MATH_BLOCK_RE.sub(r"$$\1$$", content)
    return _MATH_INLINE_RE.sub(r"$\1$", content)


def _substitute_images(content: str, material_id: UUID, image_count: int) -> str:
    """Replace [IMAGE_N] labels with markdown links; drop labels without a stored image."""
    def _repl(match: re.Match[str]) -> str:
        n = int(match.group(1))
        if not 1 <= n <= image_count:
            return ""
        return f"![Рисунок {n}](/api/v1/materials/{material_id}/images/{n})"

    return _IMAGE_N_RE.sub(_repl, content)
