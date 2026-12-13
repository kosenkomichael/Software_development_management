import asyncio
import re
from dataclasses import dataclass
from html import escape
from io import BytesIO
from urllib.parse import unquote

import httpx
from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import BufferedInputFile, CallbackQuery, InputMediaPhoto
from aiogram.types import InputRichMessage, InputRichMessageMedia, Message
from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.dollarmath import dollarmath_plugin
from PIL import Image, ImageOps

from .learning import _MATERIAL_ID, _request, _show_error, button, keyboard

router = Router()
router.callback_query.filter(F.message.chat.type == "private")
_NOTE_IMAGE = re.compile(rf"^/api/v1/materials/{_MATERIAL_ID}/images/(\d{{1,9}})$", re.I)
_MEDIA_TAG = re.compile(r'<img src="tg://photo\?id=figure-(\d+)">')
_PAGE_SIZE = 9000
_PHOTOS_PER_PAGE = 6
_CONTENTS_PAGE_SIZE = 10
_TELEGRAM_PDF_LIMIT = 50 * 1024 * 1024


def _literal_image(tokens, index, options, env) -> str:
    return escape(tokens[index].content or "Рисунок")


def _inline_math(tokens, index, options, env) -> str:
    return f"<tg-math>{escape(tokens[index].content)}</tg-math>"


def _block_math(tokens, index, options, env) -> str:
    return f"<tg-math-block>{escape(tokens[index].content)}</tg-math-block>"


def _parser() -> MarkdownIt:
    parser = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    parser.use(dollarmath_plugin)
    parser.renderer.rules.update(
        image=_literal_image, math_inline=_inline_math, math_block=_block_math,
        math_block_label=_block_math,
    )
    return parser


@dataclass(frozen=True)
class Section:
    html: str
    image_orders: tuple[int, ...]
    heading: str | None = None


def _blocks(tokens: list[Token]) -> list[list[Token]]:
    blocks = []
    for token in tokens:
        if token.level == 0 and token.nesting != -1:
            blocks.append([])
        blocks[-1].append(token)
    return blocks


def _render_block(parser: MarkdownIt, block: list[Token], env: dict) -> list[str]:
    # Telegram displays photos as standalone blocks, even when Markdown puts
    # an illustration and its surrounding text in the same paragraph.
    if block[0].type != "paragraph_open" or len(block) != 3:
        return [parser.renderer.render(block, parser.options, env)]
    children = block[1].children or []
    parts = []
    inline = []
    for child in children:
        match = _NOTE_IMAGE.fullmatch(child.attrGet("src") or "") if child.type == "image" else None
        if not match:
            inline.append(child)
            continue
        text = parser.renderer.renderInline(inline, parser.options, env).strip()
        if text:
            parts.append(f"<p>{text}</p>")
        inline = []
        caption = f"<figcaption>{escape(child.content)}</figcaption>" if child.content else ""
        parts.append(f'<figure><img src="tg://photo?id=figure-{int(match[1])}">{caption}</figure>')
    text = parser.renderer.renderInline(inline, parser.options, env).strip()
    if text:
        parts.append(f"<p>{text}</p>")
    return parts


def note_sections(markdown: str) -> list[Section]:
    parser = _parser()
    env: dict = {}
    blocks = _blocks(parser.parse(markdown, env))
    sections = []
    parts: list[str] = []
    images: list[int] = []
    size = 0
    heading = None
    for block in blocks:
        if block[0].type == "heading_open" and block[0].tag == "h2":
            if parts:
                sections.append(Section("".join(parts), tuple(images), heading))
                parts, images, size = [], [], 0
            children = block[1].children or []
            title = "".join(
                " " if token.type in {"softbreak", "hardbreak"} else token.content
                for token in children
            )
            heading = " ".join(title.split()) or "Без названия"
        for html in _render_block(parser, block, env):
            orders = [int(value) for value in _MEDIA_TAG.findall(html)]
            if parts and (size + len(html) > _PAGE_SIZE or len(images) + len(orders) > _PHOTOS_PER_PAGE):
                sections.append(Section("".join(parts), tuple(images), heading))
                parts, images, size = [], [], 0
                heading = None
            parts.append(html)
            images.extend(order for order in orders if order not in images)
            size += len(html)
    if parts:
        sections.append(Section("".join(parts), tuple(images), heading))
    return sections or [Section("<p>Конспект пуст.</p>", ())]


def _telegram_photo(data: bytes, order: int) -> InputRichMessageMedia:
    with Image.open(BytesIO(data)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail((2200, 2200))
        width, height = image.size
        if max(width, height) > 18 * min(width, height):
            canvas = Image.new("RGB", (max(width, height // 18 + 1), max(height, width // 18 + 1)), "white")
            canvas.paste(image, ((canvas.width - width) // 2, (canvas.height - height) // 2))
            image = canvas
        with BytesIO() as output:
            image.save(output, format="JPEG", quality=90)
            photo = BufferedInputFile(output.getvalue(), filename=f"figure-{order}.jpg")
    return InputRichMessageMedia(id=f"figure-{order}", media=InputMediaPhoto(media=photo))


async def _load_photo(
    api: httpx.AsyncClient, telegram_id: int, material_id: str, order: int,
) -> InputRichMessageMedia | None:
    try:
        response = await _request(api, telegram_id, "GET", f"materials/{material_id}/images/{order}")
        return await asyncio.to_thread(_telegram_photo, response.content, order)
    except (httpx.HTTPError, OSError, Image.DecompressionBombError):
        return None


async def _load_sections(
    api: httpx.AsyncClient, telegram_id: int, material_id: str, message: Message,
) -> list[Section] | None:
    try:
        note = await _request(api, telegram_id, "GET", f"materials/{material_id}/notes")
    except httpx.HTTPError as error:
        await _show_error(message, error, "Не удалось открыть конспект.")
        return None
    return note_sections(note.json()["content"])


@router.callback_query(F.data.regexp(rf"^toc:{_MATERIAL_ID}:\d{{1,5}}$"))
async def show_contents(query: CallbackQuery, api: httpx.AsyncClient) -> None:
    await query.answer()
    if not isinstance(query.message, Message) or not query.data:
        return
    _, material_id, page_string = query.data.split(":")
    sections = await _load_sections(api, query.from_user.id, material_id, query.message)
    if sections is None:
        return
    entries = [(index, section.heading) for index, section in enumerate(sections) if section.heading]
    if not entries:
        await query.message.answer("В этом конспекте нет разделов второго уровня.", reply_markup=keyboard([
            button("Читать конспект", f"notes:{material_id}:0"),
        ]))
        return
    page = min(int(page_string), (len(entries) - 1) // _CONTENTS_PAGE_SIZE)
    start = page * _CONTENTS_PAGE_SIZE
    rows = [
        [button(f"{number}. {title[:58]}", f"notes:{material_id}:{index}")]
        for number, (index, title) in enumerate(entries[start:start + _CONTENTS_PAGE_SIZE], start + 1)
    ]
    navigation = []
    if page:
        navigation.append(button("Назад", f"toc:{material_id}:{page - 1}"))
    if start + _CONTENTS_PAGE_SIZE < len(entries):
        navigation.append(button("Далее", f"toc:{material_id}:{page + 1}"))
    if navigation:
        rows.append(navigation)
    await query.message.answer("Содержание конспекта", reply_markup=keyboard(*rows))


@router.callback_query(F.data.regexp(rf"^notes:{_MATERIAL_ID}:\d{{1,5}}$"))
async def show_notes(query: CallbackQuery, api: httpx.AsyncClient) -> None:
    await query.answer()
    if not isinstance(query.message, Message) or query.bot is None or not query.data:
        return
    _, material_id, index_string = query.data.split(":")
    sections = await _load_sections(api, query.from_user.id, material_id, query.message)
    if sections is None:
        return

    index = min(int(index_string), len(sections) - 1)
    section = sections[index]
    media = await asyncio.gather(*[
        _load_photo(api, query.from_user.id, material_id, order) for order in section.image_orders
    ])
    loaded = {item.id for item in media if item is not None}
    markup = _MEDIA_TAG.sub(
        lambda match: match[0] if f"figure-{match[1]}" in loaded else "<p>Рисунок недоступен</p>",
        section.html,
    )
    navigation = []
    if index:
        navigation.append(button("Назад", f"notes:{material_id}:{index - 1}"))
    if index + 1 < len(sections):
        navigation.append(button("Далее", f"notes:{material_id}:{index + 1}"))
    rows = [navigation] if navigation else []
    if any(item.heading for item in sections):
        rows.append([button("Содержание", f"toc:{material_id}:0")])
    rows.append([button("Скачать PDF", f"pdf:{material_id}")])
    controls = keyboard(*rows)
    try:
        await query.bot.send_rich_message(
            chat_id=query.message.chat.id,
            rich_message=InputRichMessage(
                html=f"<p>Часть {index + 1} из {len(sections)}</p>{markup}",
                media=[item for item in media if item is not None] or None,
                skip_entity_detection=True,
            ),
            reply_markup=controls,
        )
    except TelegramBadRequest:
        await query.message.answer(
            "Telegram не отобразил этот раздел. Полный конспект доступен в PDF.",
            reply_markup=controls,
        )
    except TelegramAPIError:
        await query.message.answer("Не удалось отправить конспект. Попробуйте ещё раз.")


@router.callback_query(F.data.regexp(rf"^pdf:{_MATERIAL_ID}$"))
async def download_pdf(query: CallbackQuery, api: httpx.AsyncClient) -> None:
    await query.answer("Подготавливаю PDF.")
    if not isinstance(query.message, Message) or not query.data:
        return
    material_id = query.data.split(":")[1]
    try:
        response = await _request(
            api, query.from_user.id, "GET", f"materials/{material_id}/notes/pdf", timeout=85,
        )
    except httpx.HTTPError as error:
        await _show_error(query.message, error, "Не удалось подготовить PDF. Попробуйте позже.")
        return
    if len(response.content) > _TELEGRAM_PDF_LIMIT:
        await query.message.answer("Этот PDF превышает лимит Telegram. Скачайте его на сайте.")
        return
    encoded = response.headers.get("Content-Disposition", "").partition("filename*=UTF-8''")[2]
    filename = unquote(encoded) if encoded else "Конспект.pdf"
    try:
        await query.message.answer_document(BufferedInputFile(response.content, filename=filename))
    except TelegramAPIError:
        await query.message.answer("Telegram не принял PDF. Скачайте его на сайте.")
