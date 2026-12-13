import asyncio
import logging
import os

import httpx
from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.core.telegram_auth import telegram_bot_auth

from .learning import LearningState, button, router as learning_router
from .notes import router as notes_router

router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")
_PAGE_SIZE = 8
_MATERIALS_BUTTON = "Мои материалы"
_COMMANDS = [
    BotCommand(command="start", description="Начать работу с ботом"),
    BotCommand(command="materials", description="Мои материалы"),
    BotCommand(command="upload", description="Загрузить материал"),
]
_STATUS_LABELS = {
    "uploaded": "в очереди",
    "processing": "обрабатывается",
    "done": "конспект готов",
    "failed": "ошибка обработки",
}


async def show_materials(
    message: Message, api: httpx.AsyncClient, telegram_id: int, page: int = 1,
) -> None:
    try:
        response = await api.get(
            "materials/",
            params={"page": page, "page_size": _PAGE_SIZE},
            headers={"X-Telegram-User-Id": str(telegram_id)},
        )
        if response.status_code == 401:
            await message.answer("Подключите Telegram в профиле на сайте.")
            return
        response.raise_for_status()
    except httpx.HTTPError:
        await message.answer("Не удалось получить материалы. Попробуйте позже.")
        return

    data = response.json()
    lines = ["Мои материалы"]
    for item in data["items"]:
        status = _STATUS_LABELS.get(item["status"], item["status"])
        lines.append(f"• {item['original_filename'][:200]} — {status}")
    if not data["items"]:
        lines.append("На этой странице пока нет материалов.")
    rows = [[button(item["original_filename"][:60], f"material:{item['id']}")] for item in data["items"]]
    buttons = []
    if page > 1:
        buttons.append(InlineKeyboardButton(text="Назад", callback_data=f"materials:{page - 1}"))
    if page * _PAGE_SIZE < data["total"]:
        buttons.append(InlineKeyboardButton(text="Далее", callback_data=f"materials:{page + 1}"))
    if buttons:
        rows.append(buttons)
    keyboard = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
    await message.answer("\n".join(lines), reply_markup=keyboard)


@router.message(CommandStart())
async def start(message: Message, command: CommandObject, api: httpx.AsyncClient) -> None:
    if message.from_user is None:
        return
    if not command.args:
        await message.answer(
            "Подключите Telegram в профиле на сайте. После привязки можно отправить "
            "PDF, DOCX или PPTX до 20 МБ или открыть личные материалы.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text=_MATERIALS_BUTTON, callback_data="materials:1"),
            ]]),
        )
        return
    try:
        response = await api.post(
            "telegram/link/claim",
            json={"token": command.args, "telegram_user_id": message.from_user.id},
        )
        if response.status_code in {410, 422}:
            await message.answer("Ссылка недействительна. Запросите новую в профиле на сайте.")
            return
        response.raise_for_status()
    except httpx.HTTPError:
        await message.answer("Не удалось выполнить привязку. Попробуйте позже.")
        return
    code = response.json()["code"]
    await message.answer(
        f"Введите этот код в профиле на сайте, чтобы завершить привязку:\n{code}",
        protect_content=True,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=_MATERIALS_BUTTON, callback_data="materials:1"),
        ]]),
    )


@router.message(Command("materials"))
@router.message(F.text == _MATERIALS_BUTTON)
async def materials(message: Message, api: httpx.AsyncClient) -> None:
    if message.from_user is not None:
        await show_materials(message, api, message.from_user.id)


@router.callback_query(F.data.regexp(r"^materials:[1-9][0-9]{0,8}$"))
async def materials_page(query: CallbackQuery, api: httpx.AsyncClient) -> None:
    await query.answer()
    if isinstance(query.message, Message) and query.data:
        await show_materials(query.message, api, query.from_user.id, int(query.data.split(":")[1]))


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    dispatcher.include_router(learning_router)
    dispatcher.include_router(notes_router)
    learning = LearningState()
    base_url = os.getenv("BOT_API_URL", "http://api:8000/api/v1/")
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    async with (
        Bot(token).context() as bot,
        httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            headers={"X-Telegram-Bot-Auth": telegram_bot_auth(token)},
            timeout=15,
            trust_env=False,
        ) as api,
    ):
        try:
            try:
                await bot.set_my_commands(_COMMANDS, request_timeout=10)
            except TelegramAPIError:
                logging.warning("Не удалось обновить меню команд Telegram.")
            await dispatcher.start_polling(
                bot, api=api, learning=learning, allowed_updates=dispatcher.resolve_used_update_types(),
                close_bot_session=False,
            )
        finally:
            await learning.close()


if __name__ == "__main__":
    asyncio.run(main())
