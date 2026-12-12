import asyncio
import logging
import os
import time
from collections import defaultdict
from pathlib import PurePath
from io import BytesIO

import httpx
from aiogram import Bot, Dispatcher, F, Router
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, BufferedInputFile
from aiogram.exceptions import TelegramAPIError

from .api_client import Api, ApiError
from .notifications import Notifications

router = Router()
router.message.filter(F.chat.type == 'private')
api = Api(os.getenv('BOT_API_URL', 'http://api:8000/api/v1'))
states = {}
notifications = Notifications()
locks = defaultdict(asyncio.Lock)
login_times = {}
MENU = ['Мои материалы', 'Загрузить материал', 'Библиотека', 'Тренировки', 'Профиль', 'Группы доступа', 'Выйти']
MIME = {'.pdf': 'application/pdf', '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation'}


def keyboard(labels):
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=x)] for x in labels], resize_keyboard=True)


async def say(m, text, labels=None):
    text = str(text) or 'Нет данных'
    for i in range(0, len(text), 1800):
        await m.answer(text[i:i+1800], reply_markup=keyboard(labels) if labels and i+1800 >= len(text) else None)


async def call(uid, method, path, **kwargs):
    return await api.json(uid, method, path, **kwargs)


async def cancel(uid):
    s = states.pop(uid, {})
    if s.get('run_id'):
        try:
            await call(uid, 'POST', s['path']+'/cancel', json={'run_id': s['run_id']})
        except (ApiError, httpx.HTTPError):
            pass


async def menu(m, uid):
    await cancel(uid)
    if uid in api.tokens:
        await say(m, 'Главное меню LectureAI', MENU)
    else:
        await say(m, 'Войдите в существующий аккаунт. Внимание: пароль передаётся через Telegram; сообщение будет удалено по возможности. Не используйте общий чат.', ['Войти'])


async def listing(m, uid, path, kind, page=1):
    data = await call(uid, 'GET', path, params={'page': page, 'page_size': 8})
    items = data['items']
    states[uid] = {'kind': 'list', 'items': items, 'path': path, 'target': kind, 'page': page, 'total': data['total']}
    labels = [str(i+1) for i in range(len(items))]
    if page > 1: labels.append('Предыдущая')
    if page*8 < data['total']: labels.append('Следующая')
    await say(m, '\n'.join(f"{i+1}. {x.get('title') or x.get('original_filename')} {x.get('status', '')}" for i,x in enumerate(items)) or 'Список пуст', labels+['Меню'])


async def detail(m, uid, item, kind):
    path = {'material': 'materials/', 'public': 'public-materials/', 'training': 'public-quizzes/'}[kind]+item['id']
    states[uid] = {'kind': kind, 'path': path, 'item': item}
    labels = {'material': ['Конспект', 'Обновить конспект', 'Создать тест', 'Статус', 'Пройти тест', 'История', 'Скачать', 'В избранное', 'Переименовать', 'Удалить'], 'public': ['Конспект', 'Импортировать', 'Скачать'], 'training': ['Пройти тест', 'Рейтинг']}[kind]
    await say(m, item.get('title') or item.get('original_filename'), labels+['Меню'])


async def question(m, s):
    q = s['questions'][s['index']]
    selected = s['answers'].get(q['id'], [])
    lines = [f"Вопрос {s['index']+1}/{len(s['questions'])}", q['text'], 'Выберите один или несколько вариантов.' if q['question_type']=='multiple' else 'Выберите один вариант.']
    for i,a in enumerate(q['answers']):
        lines.append(f"{i+1}. {'✓ ' if a['id'] in selected else ''}{a['text']}")
    await say(m, '\n'.join(lines), [str(i+1) for i in range(len(q['answers']))]+['Назад', 'Далее', 'Завершить', 'Меню'])


async def begin(m, uid, s):
    public = s['kind']=='training'
    path = s['path'] if public else s['path']+'/quiz'
    quiz = await call(uid, 'GET', path)
    if quiz['status']!='done' or not quiz['questions']:
        await say(m, 'Тест пока не готов.'); return
    run = await call(uid, 'POST', path+'/start') if public else {}
    s = {'kind':'quiz', 'path':path, 'questions':quiz['questions'], 'quiz_id':quiz['id'], 'index':0, 'answers':{}, 'run_id':run.get('run_id'), 'last':time.monotonic()}
    states[uid] = s
    await question(m,s)


async def heartbeat():
    while True:
        await asyncio.sleep(30)
        for uid in list(states):
            async with locks[uid]:
                s = states.get(uid, {})
                if not s.get('run_id'): continue
                if time.monotonic()-s['last'] > 900:
                    await cancel(uid); continue
                try:
                    await call(uid,'POST',s['path']+'/heartbeat',json={'run_id':s['run_id']})
                except ApiError as e:
                    if e.status in (401,404,409): states.pop(uid,None)
                except httpx.HTTPError:
                    pass


async def handle(m, uid):
    text = m.text or ''
    s = states.get(uid,{})
    kind = s.get('kind')
    if text in ('/start','/help','/cancel','Меню') and kind != 'password' or text == '/cancel':
        await menu(m,uid); return
    if text == 'Выйти' and kind != 'password':
        await cancel(uid)
        notifications.clear(uid)
        token = api.tokens.pop(uid,None)
        if token:
            await call(uid,'POST','auth/logout',auth=False,json={'refresh_token':token['refresh_token']})
        await menu(m,uid); return
    if uid not in api.tokens:
        if text == 'Войти':
            states[uid]={'kind':'email'}; await say(m,'Введите email',['Меню']); return
        if kind=='email' and text:
            states[uid]={'kind':'password','email':text.strip()}; await say(m,'Введите пароль',['Меню']); return
        if kind=='password' and text:
            try: await m.delete()
            except TelegramAPIError: pass
            if time.monotonic()-login_times.get(uid,-100) < 3:
                await say(m,'Подождите несколько секунд.'); return
            login_times[uid]=time.monotonic()
            api.tokens[uid]=await call(uid,'POST','auth/login',auth=False,json={'email':s['email'],'password':text})
            await menu(m,uid); return
        await menu(m,uid); return
    if text in MENU:
        await cancel(uid)
        if text=='Мои материалы': await listing(m,uid,'materials/','material')
        elif text=='Библиотека': await listing(m,uid,'public-materials','public')
        elif text=='Тренировки': await listing(m,uid,'public-quizzes','training')
        elif text=='Загрузить материал':
            states[uid]={'kind':'upload'}; await say(m,'Отправьте PDF, DOCX или PPTX до 20 МБ.',['Меню'])
        elif text=='Профиль':
            me=await call(uid,'GET','auth/me'); stats=await call(uid,'GET','auth/me/stats'); activity=await call(uid,'GET','auth/me/activity')
            avg=stats['average_score']; await say(m,f"{me['email']}\nМатериалов: {stats['materials_count']}\nПопыток: {stats['attempts_count']}\nСредний балл: {avg*100:.0f}%" if avg is not None else f"{me['email']}\nМатериалов: {stats['materials_count']}\nПопыток: {stats['attempts_count']}")
            await say(m,'Последняя активность:\n'+'\n'.join(x['title'] for x in activity['items']),['Меню'])
        elif text=='Группы доступа':
            groups=await call(uid,'GET','sharing-groups'); await say(m,'\n'.join(g['name']+': '+', '.join(g['emails']) for g in groups) or 'Нет групп',['Меню'])
        return
    if m.document:
        d=m.document; name=PurePath(d.file_name or '').name; mime=MIME.get(PurePath(name).suffix.lower())
        if not mime or not d.file_size or d.file_size>20*1024*1024:
            await say(m,'Неподдерживаемый формат или размер.'); return
        buf=BytesIO(); await m.bot.download(d,destination=buf)
        item=await call(uid,'POST','materials/upload',files={'file':(name,buf.getvalue(),mime)})
        notifications.add(uid, m.chat.id, 'materials/'+item['id'], 'notes', item.get('original_filename') or name)
        await cancel(uid)
        await detail(m,uid,item,'material')
        await say(m,'Сообщу, когда конспект будет готов.')
        return
    if kind=='list':
        if text=='Следующая' and s['page']*8<s['total']: await listing(m,uid,s['path'],s['target'],s['page']+1); return
        if text=='Предыдущая' and s['page']>1: await listing(m,uid,s['path'],s['target'],s['page']-1); return
        if text.isdecimal() and 1<=int(text)<=len(s['items']): await detail(m,uid,s['items'][int(text)-1],s['target']); return
    if kind=='quiz':
        s['last']=time.monotonic(); q=s['questions'][s['index']]
        if text.isdecimal() and 1<=int(text)<=len(q['answers']):
            a=q['answers'][int(text)-1]['id']; selected=s['answers'].setdefault(q['id'],[])
            if q['question_type']=='single': selected[:]=[a]
            elif a in selected: selected.remove(a)
            else: selected.append(a)
        elif text=='Назад': s['index']=max(0,s['index']-1)
        elif text=='Далее': s['index']=min(len(s['questions'])-1,s['index']+1)
        elif text=='Завершить':
            body={'quiz_id':s['quiz_id'],'answers':[{'question_id':q['id'],'selected_ids':s['answers'].get(q['id'],[])} for q in s['questions']]}
            if s['run_id']: body['run_id']=s['run_id']
            result=await call(uid,'POST',s['path']+'/submit',json=body)
            states.pop(uid,None)
            await say(m,f"Результат: {result['correct']}/{result['total']} ({result['score']*100:.0f}%)",['Меню']); return
        await question(m,s); return
    if kind in ('rename','delete'):
        if kind=='rename' and text:
            item=await call(uid,'PATCH',s['path'],json={'original_filename':text}); await detail(m,uid,item,'material'); return
        if kind=='delete' and text=='Подтвердить удаление':
            await call(uid,'DELETE',s['path']); notifications.remove_material(uid,s['path']); await menu(m,uid); return
    if kind in ('material','public','training'):
        path=s['path']
        if text=='Конспект':
            data=await call(uid,'GET',path+('/notes' if kind=='material' else '')); await say(m,data['content' if kind=='material' else 'note_content']); return
        if text=='Пройти тест' and kind!='public': await begin(m,uid,s); return
        if text=='Рейтинг' and kind=='training':
            data=await call(uid,'GET',path+'/leaderboard'); await say(m,'\n'.join(f"{x['rank']}. {x['name']} — {x['score']*100:.0f}%" for x in data['items']) or 'Нет результатов'); return
        if text=='Импортировать' and kind=='public':
            await call(uid,'POST',path+'/import'); await say(m,'Материал доступен в личной библиотеке.'); return
        if text=='Скачать' and kind in ('material','public'):
            if kind=='material':
                data=await call(uid,'GET',path); url=data['download_url']
                from urllib.parse import urlsplit, parse_qs
                token=parse_qs(urlsplit(url).query)['token'][0]
                r=await api.request(uid,'GET',path+'/download',auth=False,params={'token':token}); name=data['original_filename']
            else:
                data=await call(uid,'GET',path); r=await api.request(uid,'GET',path+'/download'); name=data['filename']
            if len(r.content)>50*1024*1024: await say(m,'Файл слишком большой для Telegram.'); return
            await m.answer_document(BufferedInputFile(r.content,filename=name)); return
        if kind=='material':
            if text in ('Создать тест','Обновить конспект'):
                target = 'quiz' if text=='Создать тест' else 'notes'
                previous = await call(uid,'GET',path+'/'+target+'/status')
                await call(uid,'POST',path+('/quiz/generate' if target=='quiz' else '/notes/regenerate'))
                notifications.add(uid,m.chat.id,path,target,s['item'].get('original_filename') or s['item'].get('title') or path,previous.get('quiz_id' if target=='quiz' else 'note_id'))
                await say(m,'Запрос принят. Сообщу, когда результат будет готов.'); return
            if text=='Статус':
                data=await call(uid,'GET',path); await say(m,'Материал: '+data['status']);
                try: await say(m,'Тест: '+(await call(uid,'GET',path+'/quiz/status'))['status'])
                except ApiError as e:
                    if e.status!=404: raise
                return
            if text=='История':
                data=await call(uid,'GET',path+'/quiz/attempts'); await say(m,'\n'.join(f"{x['created_at']}: {x['correct']}/{x['total']}" for x in data['items']) or 'Нет попыток'); return
            if text=='В избранное': await call(uid,'PATCH',path,json={'is_favorite':True}); await say(m,'Добавлено.'); return
            if text=='Переименовать': s['kind']='rename'; await say(m,'Введите новое имя',['Меню']); return
            if text=='Удалить': s['kind']='delete'; await say(m,'Удалить материал?',['Подтвердить удаление','Меню']); return
    await say(m,'Выберите действие или нажмите Меню.')


@router.message()
async def dispatch(m: Message):
    uid=m.from_user.id
    async with locks[uid]:
        try:
            await handle(m,uid)
        except ApiError as e:
            if e.status==401:
                if uid in api.tokens: api.tokens.pop(uid,None)
                states.pop(uid,None)
                notifications.clear(uid)
                await say(m,'Вход не выполнен или сессия истекла.',['Войти'])
            else: await say(m,f'Операция не выполнена (HTTP {e.status}). Проверьте состояние в меню.')
        except (httpx.HTTPError, TelegramAPIError):
            await say(m,'Ошибка связи. Проверьте состояние операции перед повтором.')
        except Exception:
            logging.error('Ошибка обработки запроса без вывода персональных данных')
            await say(m,'Не удалось выполнить операцию.',['Меню'])


async def main():
    logging.basicConfig(level=logging.WARNING)
    bot=Bot(os.environ['TELEGRAM_BOT_TOKEN']); dp=Dispatcher(); dp.include_router(router)
    tasks=[asyncio.create_task(heartbeat()), asyncio.create_task(notifications.run(api,bot,locks))]
    try:
        await dp.start_polling(bot,allowed_updates=['message'])
    finally:
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True); await api.client.aclose(); await bot.session.close()


if __name__=='__main__': asyncio.run(main())
