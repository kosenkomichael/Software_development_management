import asyncio
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import PurePosixPath
from secrets import token_hex

import httpx
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")
_MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
_FILE_LIMIT = 20 * 1024 * 1024
_MATERIAL_ID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_BOT_STATUS = {
    "uploaded": "Конспект в очереди.",
    "processing": "Конспект обрабатывается.",
    "done": "Конспект готов.",
    "failed": "Не удалось создать конспект. Статус можно проверить на сайте.",
}


def button(text: str, action: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=action)


def keyboard(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


def _headers(telegram_id: int) -> dict[str, str]:
    return {"X-Telegram-User-Id": str(telegram_id)}


async def _request(
    api: httpx.AsyncClient, telegram_id: int, method: str, path: str, **kwargs,
) -> httpx.Response:
    response = await api.request(method, path, headers=_headers(telegram_id), **kwargs)
    response.raise_for_status()
    return response


async def _show_error(message: Message, error: httpx.HTTPError, fallback: str) -> None:
    status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
    await message.answer({
        401: "Подключите Telegram в профиле на сайте.",
        404: "Материал или тест больше недоступен.",
        413: "Файл слишком большой.",
        415: "Поддерживаются PDF, DOCX и PPTX.",
    }.get(status, fallback))


@dataclass
class QuizRun:
    material_id: str
    quiz_id: str
    questions: list[dict]
    nonce: str = field(default_factory=lambda: token_hex(6))
    selected: dict[str, set[str]] = field(default_factory=dict)
    index: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    submitted: bool = False

    @property
    def question(self) -> dict:
        return self.questions[self.index]

    def toggle(self, option: int) -> None:
        question = self.question
        answer_id = question["answers"][option]["id"]
        selected = self.selected.setdefault(question["id"], set())
        if question["question_type"] == "single":
            selected.clear()
            selected.add(answer_id)
        elif answer_id in selected:
            selected.remove(answer_id)
        else:
            selected.add(answer_id)

    def submission(self) -> dict:
        return {
            "quiz_id": self.quiz_id,
            "answers": [
                {"question_id": q["id"], "selected_ids": sorted(self.selected.get(q["id"], ()))}
                for q in self.questions
            ],
        }

    def markup(self) -> InlineKeyboardMarkup:
        prefix = f"answer:{self.nonce}:{self.index}:"
        selected = self.selected.get(self.question["id"], set())
        options = [
            button(f"{'✓ ' if a['id'] in selected else ''}{i + 1}", prefix + str(i))
            for i, a in enumerate(self.question["answers"])
        ]
        rows = [options[i:i + 5] for i in range(0, len(options), 5)]
        navigation = [button("Назад", prefix + "back")] if self.index else []
        if self.index + 1 < len(self.questions):
            navigation.append(button("Далее", prefix + "next"))
        else:
            navigation.append(button("Завершить", prefix + "finish"))
        return keyboard(*rows, navigation)


class LearningState:
    def __init__(self) -> None:
        self.quizzes: dict[int, QuizRun] = {}
        self.watches: dict[tuple[int, str, str], asyncio.Task] = {}

    def watch(
        self, api: httpx.AsyncClient, bot: Bot, telegram_id: int, chat_id: int,
        material_id: str, resource: str, previous_id: str | None = None,
    ) -> bool:
        key = telegram_id, material_id, resource
        if key in self.watches:
            return False
        task = asyncio.create_task(
            _watch_ready(api, bot, telegram_id, chat_id, material_id, resource, previous_id)
        )
        self.watches[key] = task
        task.add_done_callback(lambda _: self.watches.pop(key, None))
        return True

    async def close(self) -> None:
        tasks = list(self.watches.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _watch_ready(
    api: httpx.AsyncClient, bot: Bot, telegram_id: int, chat_id: int,
    material_id: str, resource: str, previous_id: str | None,
) -> None:
    try:
        failed_polls = 0
        async with asyncio.timeout(24 * 60 * 60):
            while True:
                await asyncio.sleep(15)
                try:
                    response = await _request(
                        api, telegram_id, "GET", f"materials/{material_id}/{resource}/status"
                    )
                except httpx.HTTPStatusError as error:
                    if error.response.status_code in {401, 403, 404}:
                        return
                    continue
                except httpx.RequestError:
                    continue
                status = response.json()
                identifier = status["note_id" if resource == "notes" else "quiz_id"]
                # Celery may retry a failed generation, so give it time before reporting failure.
                failed = status["status"] == "failed" and (
                    resource == "notes" or identifier not in {None, previous_id}
                )
                failed_polls = failed_polls + 1 if failed else 0
                ready = status["status"] == "done" and identifier not in {None, previous_id}
                if not ready and failed_polls < 5:
                    continue
                if ready:
                    text = "Конспект готов." if resource == "notes" else "Тест готов."
                else:
                    text = "Обработка завершилась ошибкой. Проверьте статус материала."
                action = "quiz" if ready and resource == "quiz" else "material"
                try:
                    await bot.send_message(
                        chat_id, text,
                        reply_markup=keyboard([button("Открыть", f"{action}:{material_id}")]),
                    )
                    return
                except TelegramForbiddenError:
                    return
                except TelegramRetryAfter as error:
                    await asyncio.sleep(error.retry_after)
                except TelegramAPIError:
                    continue
    except TimeoutError:
        return


@router.message(Command("upload"))
async def upload_help(message: Message) -> None:
    await message.answer("Отправьте PDF, DOCX или PPTX документом, до 20 МБ.")


@router.message(F.document)
async def upload_document(message: Message, api: httpx.AsyncClient, learning: LearningState) -> None:
    if message.from_user is None or message.document is None or message.bot is None:
        return
    telegram_id = message.from_user.id
    document = message.document
    filename = PurePosixPath((document.file_name or "").replace("\\", "/")).name
    mime = _MIME_TYPES.get(PurePosixPath(filename).suffix.lower())
    if mime is None:
        await message.answer("Поддерживаются PDF, DOCX и PPTX.")
        return
    if document.file_size is not None and not 0 < document.file_size <= _FILE_LIMIT:
        await message.answer("Отправьте непустой документ размером до 20 МБ.")
        return
    try:
        await _request(api, telegram_id, "GET", "materials/", params={"page_size": 1})
        with BytesIO() as data:
            await message.bot.download(document, destination=data)
            if not 0 < data.getbuffer().nbytes <= _FILE_LIMIT:
                await message.answer("Отправьте непустой документ размером до 20 МБ.")
                return
            data.seek(0)
            result = await _request(
                api, telegram_id, "POST", "materials/upload", files={"file": (filename, data, mime)},
            )
    except httpx.HTTPError as error:
        await _show_error(message, error, "Проверьте список материалов перед повторной загрузкой.")
        return
    except (TelegramAPIError, TimeoutError):
        await message.answer("Не удалось скачать файл из Telegram. Попробуйте ещё раз.")
        return

    material_id = result.json()["id"]
    learning.watch(api, message.bot, telegram_id, message.chat.id, material_id, "notes")
    await message.answer(
        "Файл принят. Сообщу, когда конспект будет готов.",
        reply_markup=keyboard([button("Статус материала", f"material:{material_id}")]),
    )


@router.callback_query(F.data.regexp(rf"^material:{_MATERIAL_ID}$"))
async def material_status(query: CallbackQuery, api: httpx.AsyncClient) -> None:
    await query.answer()
    if not isinstance(query.message, Message) or not query.data:
        return
    material_id = query.data.split(":")[1]
    try:
        notes = await _request(api, query.from_user.id, "GET", f"materials/{material_id}/notes/status")
        status = notes.json()["status"]
        rows = [[button("Обновить статус", f"material:{material_id}")]]
        if status == "done":
            rows.insert(0, [
                button("Читать конспект", f"notes:{material_id}:0"),
                button("Содержание", f"toc:{material_id}:0"),
            ])
            rows.insert(1, [button("Скачать PDF", f"pdf:{material_id}")])
            quiz = await _request(api, query.from_user.id, "GET", f"materials/{material_id}/quiz/status")
            current = quiz.json()
            if current["status"] == "done":
                rows.insert(0, [button("Пройти тест", f"quiz:{material_id}")])
            elif current["status"] != "processing" or current["quiz_id"] is None:
                rows.insert(0, [button("Создать тест", f"generate:{material_id}")])
        await query.message.answer(_BOT_STATUS[status], reply_markup=keyboard(*rows))
    except httpx.HTTPError as error:
        await _show_error(query.message, error, "Не удалось получить статус.")


@router.callback_query(F.data.regexp(rf"^generate:{_MATERIAL_ID}$"))
async def generate_quiz(query: CallbackQuery, api: httpx.AsyncClient, learning: LearningState) -> None:
    await query.answer()
    if not isinstance(query.message, Message) or query.bot is None or not query.data:
        return
    material_id = query.data.split(":")[1]
    telegram_id = query.from_user.id
    key = telegram_id, material_id, "quiz"
    if key in learning.watches:
        await query.message.answer("Тест уже обрабатывается.")
        return
    own_watch = False
    try:
        current = await _request(api, telegram_id, "GET", f"materials/{material_id}/quiz/status")
        status = current.json()
        if status["status"] == "done":
            await query.message.answer("Тест готов.", reply_markup=keyboard([
                button("Пройти тест", f"quiz:{material_id}"),
            ]))
            return
        # Reserve the watch before posting so simultaneous button presses don't enqueue twice.
        already_processing = status["status"] == "processing" and status["quiz_id"] is not None
        own_watch = learning.watch(
            api, query.bot, telegram_id, query.message.chat.id, material_id, "quiz",
            None if already_processing else status["quiz_id"],
        )
        if own_watch and not already_processing:
            await _request(api, telegram_id, "POST", f"materials/{material_id}/quiz/generate")
    except httpx.HTTPError as error:
        watch = learning.watches.get(key)
        if own_watch and watch is not None and isinstance(error, httpx.HTTPStatusError):
            watch.cancel()
        await _show_error(query.message, error, "Проверьте статус теста через «Мои материалы».")
        return
    await query.message.answer("Тест обрабатывается. Сообщу, когда он будет готов.")


async def _show_question(message: Message, run: QuizRun) -> None:
    question = run.question
    instruction = "Выберите несколько вариантов." if question["question_type"] == "multiple" else "Выберите один вариант."
    lines = [f"Вопрос {run.index + 1}/{len(run.questions)}", question["text"], instruction]
    lines.extend(f"{i}. {item['text']}" for i, item in enumerate(question["answers"], 1))
    text = "\n".join(lines)
    chunks = [text[i:i + 3500] for i in range(0, len(text), 3500)]
    for chunk in chunks[:-1]:
        await message.answer(chunk)
    await message.answer(chunks[-1], reply_markup=run.markup())


@router.callback_query(F.data.regexp(rf"^quiz:{_MATERIAL_ID}$"))
async def start_quiz(query: CallbackQuery, api: httpx.AsyncClient, learning: LearningState) -> None:
    await query.answer()
    if not isinstance(query.message, Message) or not query.data:
        return
    material_id = query.data.split(":")[1]
    telegram_id = query.from_user.id
    try:
        response = await _request(api, telegram_id, "GET", f"materials/{material_id}/quiz")
    except httpx.HTTPError as error:
        await _show_error(query.message, error, "Тест ещё обрабатывается. Проверьте статус позже.")
        return
    data = response.json()
    if not data["questions"]:
        await query.message.answer("В этом тесте пока нет вопросов.")
        return
    run = QuizRun(material_id, data["id"], data["questions"])
    learning.quizzes[telegram_id] = run
    await _show_question(query.message, run)


@router.callback_query(F.data.regexp(r"^answer:[0-9a-f]{12}:[0-9]+:([0-9]+|back|next|finish)$"))
async def answer_quiz(query: CallbackQuery, api: httpx.AsyncClient, learning: LearningState) -> None:
    if not isinstance(query.message, Message) or not query.data:
        await query.answer()
        return
    telegram_id = query.from_user.id
    _, nonce, index, action = query.data.split(":")
    run = learning.quizzes.get(telegram_id)
    if run is None or run.nonce != nonce:
        await query.answer("Откройте актуальный тест через «Мои материалы».")
        return
    async with run.lock:
        if learning.quizzes.get(telegram_id) is not run or run.index != int(index) or run.submitted:
            await query.answer("Эта кнопка больше не активна.")
            return
        await query.answer()
        if action.isdecimal():
            option = int(action)
            if option < len(run.question["answers"]):
                previous = run.markup()
                run.toggle(option)
                updated = run.markup()
                if previous != updated:
                    await query.message.edit_reply_markup(reply_markup=updated)
            return
        if action == "back" and run.index > 0:
            run.index -= 1
        elif action == "next" and run.index + 1 < len(run.questions):
            run.index += 1
        elif action == "finish" and run.index + 1 == len(run.questions):
            await _submit_quiz(query.message, api, telegram_id, run)
            return
        else:
            return
        await query.message.edit_reply_markup(reply_markup=None)
        await _show_question(query.message, run)


async def _submit_quiz(
    message: Message, api: httpx.AsyncClient, telegram_id: int, run: QuizRun,
) -> None:
    run.submitted = True
    try:
        response = await _request(
            api, telegram_id, "POST", f"materials/{run.material_id}/quiz/submit",
            json=run.submission(),
        )
    except httpx.HTTPError as error:
        await _show_error(message, error, "Проверьте историю теста на сайте перед новой попыткой.")
        return
    result = response.json()
    await message.edit_reply_markup(reply_markup=None)
    await message.answer(
        f"Результат: {result['correct']} из {result['total']} ({result['score']:.0%}). "
        "Попытка сохранена в личной истории.",
        reply_markup=keyboard([button("Мои материалы", "materials:1")]),
    )
