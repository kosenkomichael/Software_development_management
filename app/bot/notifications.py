"""Track generations initiated in the bot, for the current login session."""
import asyncio
import time
from dataclasses import dataclass

import httpx
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError

from .api_client import ApiError


@dataclass
class Watch:
    chat_id: int
    path: str
    kind: str
    name: str
    previous_id: str | None
    deadline: float


class Notifications:
    def __init__(self):
        self.pending = {}

    def add(self, uid, chat_id, path, kind, name, previous_id=None):
        self.pending[uid, path, kind] = Watch(
            chat_id, path, kind, name, previous_id, time.monotonic() + 86400
        )

    def clear(self, uid):
        for key in list(self.pending):
            if key[0] == uid:
                self.pending.pop(key, None)

    def remove_material(self, uid, path):
        for key in list(self.pending):
            if key[:2] == (uid, path):
                self.pending.pop(key, None)

    async def check(self, key, api, bot):
        watch = self.pending.get(key)
        if watch is None:
            return
        uid = key[0]
        if uid not in api.tokens or time.monotonic() >= watch.deadline:
            self.pending.pop(key, None)
            return
        try:
            data = await api.json(uid, 'GET', watch.path + '/' + watch.kind + '/status')
            result_id = data.get('note_id' if watch.kind == 'notes' else 'quiz_id')
            if data['status'] != 'done' or not result_id or result_id == watch.previous_id:
                # A failed old quiz is not evidence that the new generation failed.
                if data['status'] == 'failed' and (watch.kind == 'notes' or (result_id and result_id != watch.previous_id)):
                    self.pending.pop(key, None)
                return
            label = 'Конспект' if watch.kind == 'notes' else 'Тест'
            await bot.send_message(watch.chat_id, f'✅ {label} готов!\nМатериал: {watch.name[:500]}')
            self.pending.pop(key, None)
        except ApiError as exc:
            if exc.status == 401:
                api.tokens.pop(uid, None)
                self.clear(uid)
            elif exc.status in (403, 404):
                self.pending.pop(key, None)
        except TelegramForbiddenError:
            self.clear(uid)
        except (httpx.HTTPError, TelegramAPIError):
            pass  # Retry on the next polling cycle.

    async def run(self, api, bot, locks):
        while True:
            await asyncio.sleep(30)
            for key in list(self.pending):
                async with locks[key[0]]:
                    await self.check(key, api, bot)
