import re
import os
import json
import ast
import random
import operator
import asyncio
import ipaddress
import socket
import subprocess
import time
from collections import Counter, defaultdict, deque
from pathlib import Path
from urllib.parse import quote, urlparse
from io import BytesIO
from datetime import datetime, timedelta

import qrcode
import requests
from langdetect import detect, DetectorFactory
from deep_translator import GoogleTranslator
from telethon import TelegramClient, events
from telethon.tl.types import (
    MessageEntityBold,
    MessageEntityItalic,
    MessageEntityCode,
    MessageEntityBlockquote,
)
from telethon.tl.functions.users import GetFullUserRequest
from ai_assistant import LocalAIAssistant

DetectorFactory.seed = 0

API_ID = 123456 # API ID
API_HASH = 'your_api_hash' # API HASH
SESSION_NAME = 'xfinww_session'

PREFIX = '.'
TEMP_DELAY = 60  

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AI_ASSISTANT = LocalAIAssistant(BASE_DIR)
NOTES_FILE = os.path.join(BASE_DIR, 'notes.json')
REMINDERS_FILE = os.path.join(BASE_DIR, 'reminders.json')
BUFFER_FILE = os.path.join(BASE_DIR, 'buffer.json')
CLIP_FILE = os.path.join(BASE_DIR, 'clip.json')
WATCH_FILE = os.path.join(BASE_DIR, 'watch.json')
TMP_DIR = os.path.join(BASE_DIR, '.userbot_tmp')
os.makedirs(TMP_DIR, exist_ok=True)
MAX_DOWNLOAD_MB = 500
AUTPOST_MIN_MINUTES = 30

OWNER_ID = None  

SEPARATOR = '─' * 18

WEEKDAYS = ['Понедельник', 'Вторник', 'Среда', 'Четверг',
            'Пятница', 'Суббота', 'Воскресенье']

def _u16len(s: str) -> int:
    return len(s.encode('utf-16-le')) // 2

class Msg:

    def __init__(self):
        self._parts = []
        self._entities = []
        self._offset = 0

    def _add(self, s, *entity_types):
        s = str(s)
        if not s:
            return self
        length = _u16len(s)
        for et in entity_types:
            self._entities.append(et(offset=self._offset, length=length))
        self._parts.append(s)
        self._offset += length
        return self

    
    def text(self, s):
        return self._add(s)

    def bold(self, s):
        return self._add(s, MessageEntityBold)

    def italic(self, s):
        return self._add(s, MessageEntityItalic)

    def code(self, s):
        return self._add(s, MessageEntityCode)

    def quote(self, s):
        return self._add(s, MessageEntityBlockquote)

    def nl(self, n=1):
        return self._add('\n' * n)

    
    def title(self, s, sep=True):
        self.bold(s).nl()
        if sep:
            self.text(SEPARATOR).nl()
        return self

    def line(self, s=''):
        return self.text(s).nl()

    def field(self, label, value, code=False):
        self.bold(f'{label}:').text(' ')
        if code:
            self.code(value)
        else:
            self.text(value)
        return self.nl()

    def block(self, label, content):
        return self.bold(label).nl().quote(content).nl()

    def build(self):
        entities = sorted(self._entities, key=lambda e: e.offset)
        
        return ''.join(self._parts).rstrip('\n'), entities

def shorten(s, limit):
    s = str(s)
    return s if len(s) <= limit else s[:limit - 1] + '…'

def error_msg(text):
    return Msg().title('Ошибка').line(text)

_AUTO_OUTGOING_TTL = 20.0
_AUTO_OUTGOING_TEXTS = defaultdict(deque)

def _remember_auto_outgoing(text):
    if text:
        _AUTO_OUTGOING_TEXTS[str(text)].append(time.monotonic())

def _forget_auto_outgoing(text):
    if not text:
        return
    queue = _AUTO_OUTGOING_TEXTS.get(str(text))
    if queue:
        queue.popleft()
        if not queue:
            _AUTO_OUTGOING_TEXTS.pop(str(text), None)

def _consume_auto_outgoing(text):
    if not text:
        return False
    key = str(text)
    queue = _AUTO_OUTGOING_TEXTS.get(key)
    if not queue:
        return False
    now = time.monotonic()
    while queue and now - queue[0] > _AUTO_OUTGOING_TTL:
        queue.popleft()
    if queue:
        queue.popleft()
        if not queue:
            _AUTO_OUTGOING_TEXTS.pop(key, None)
        return True
    _AUTO_OUTGOING_TEXTS.pop(key, None)
    return False

async def send(client, chat_id, msg, **kwargs):
    text, entities = msg.build()
    _remember_auto_outgoing(text)
    try:
        return await client.send_message(chat_id, text, formatting_entities=entities, **kwargs)
    except Exception:
        _forget_auto_outgoing(text)
        raise

async def send_file(client, chat_id, file, **kwargs):
    caption = kwargs.get('caption') or ''
    _remember_auto_outgoing(caption)
    try:
        return await client.send_file(chat_id, file, **kwargs)
    except Exception:
        _forget_auto_outgoing(caption)
        raise

async def schedule_delete(client, chat_id, msg_id, delay=TEMP_DELAY, track_set=None):
    await asyncio.sleep(delay)
    try:
        await client.delete_messages(chat_id, msg_id)
    except Exception:
        pass
    if track_set is not None:
        track_set.discard(msg_id)

async def send_temp_message(client, chat_id, msg, reply_to=None, link_preview=None,
                            delay=TEMP_DELAY, track_set=None):
    kwargs = {}
    if reply_to is not None:
        kwargs['reply_to'] = reply_to
    if link_preview is not None:
        kwargs['link_preview'] = link_preview
    sent = await send(client, chat_id, msg, **kwargs)
    if track_set is not None:
        track_set.add(sent.id)
    asyncio.create_task(schedule_delete(client, chat_id, sent.id, delay, track_set))
    return sent

async def edit_temp(event, client, msg):
    text, entities = msg.build()
    await event.edit(text, formatting_entities=entities)
    asyncio.create_task(schedule_delete(client, event.chat_id, event.id))

def load_json_state(path, default):
    if not os.path.exists(path):
        return default
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)

def save_json_state(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

state = load_json_state(NOTES_FILE, {'next_id': 1, 'notes': []})
clip_state = load_json_state(CLIP_FILE, {'text': ''})
watch_state = load_json_state(WATCH_FILE, {'words': []})
watch_words = set(str(x) for x in watch_state.get('words', []))
AFK_STATE = None
AFK_REPLIED = set()
autopost_tasks = {}

def save_state():
    save_json_state(NOTES_FILE, state)

def get_note(note_id):
    for n in state['notes']:
        if n['id'] == note_id:
            return n
    return None

def add_note(content):
    note = {'id': state['next_id'], 'content': content}
    state['notes'].append(note)
    state['next_id'] += 1
    save_state()
    return note

def delete_note(note_id):
    state['notes'] = [n for n in state['notes'] if n['id'] != note_id]
    save_state()

pending_deletions = {}          
note_list_message_ids = set()

rstate = load_json_state(REMINDERS_FILE, {'next_id': 1, 'reminders': []})

def save_rstate():
    save_json_state(REMINDERS_FILE, rstate)

def get_reminder(reminder_id):
    for r in rstate['reminders']:
        if r['id'] == reminder_id:
            return r
    return None

def add_reminder(chat_id, dt, text):
    reminder = {'id': rstate['next_id'], 'chat_id': chat_id, 'time': dt.isoformat(), 'text': text}
    rstate['reminders'].append(reminder)
    rstate['next_id'] += 1
    save_rstate()
    return reminder

def delete_reminder(reminder_id):
    rstate['reminders'] = [r for r in rstate['reminders'] if r['id'] != reminder_id]
    save_rstate()

pending_reminder_deletions = {}  
reminder_tasks = {}              
active_timers = {}               

buffer_state = load_json_state(BUFFER_FILE, {'next_id': 1, 'items': []})
pending_buffer_deletions = {}  

def save_buffer_state():
    save_json_state(BUFFER_FILE, buffer_state)

def get_buffer_item(item_id):
    for it in buffer_state['items']:
        if it['id'] == item_id:
            return it
    return None

def add_buffer_item(text):
    item = {'id': buffer_state['next_id'], 'text': text}
    buffer_state['items'].append(item)
    buffer_state['next_id'] += 1
    save_buffer_state()
    return item

def delete_buffer_item(item_id):
    buffer_state['items'] = [it for it in buffer_state['items'] if it['id'] != item_id]
    save_buffer_state()

def ru_plural(n, one, few, many):
    n = abs(int(n))
    n1 = n % 10
    n2 = n % 100
    if 10 < n2 < 20:
        return many
    if n1 == 1:
        return one
    if 1 < n1 < 5:
        return few
    return many

_DURATION_UNITS = [
    (86400, ('день', 'дня', 'дней')),
    (3600, ('час', 'часа', 'часов')),
    (60, ('минута', 'минуты', 'минут')),
    (1, ('секунда', 'секунды', 'секунд')),
]

def format_duration(seconds):
    seconds = int(seconds)
    if seconds <= 0:
        return '0 секунд'
    parts = []
    remaining = seconds
    for unit_sec, forms in _DURATION_UNITS:
        value = remaining // unit_sec
        if value > 0:
            parts.append(f"{value} {ru_plural(value, *forms)}")
            remaining -= value * unit_sec
        if len(parts) >= 2:
            break
    return ' '.join(parts) if parts else '0 секунд'

def parse_duration(arg):
    cleaned = arg.strip().lower().replace(' ', '')
    m = re.match(r'^(\d+)([а-яё]+|s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)$', cleaned, re.IGNORECASE)
    if not m:
        return None
    num = int(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith('сек') or unit in ('s', 'sec', 'secs', 'second', 'seconds'):
        return num
    if unit.startswith('мин') or unit in ('m', 'min', 'mins', 'minute', 'minutes'):
        return num * 60
    if unit.startswith('час') or unit in ('h', 'hr', 'hrs', 'hour', 'hours'):
        return num * 3600
    if unit.startswith('д') or unit in ('d', 'day', 'days'):
        return num * 86400
    return None

def parse_reminder_time(arg):
    m = re.match(r'^(\d{1,2}):(\d{2})\s+(.+)$', arg.strip())
    if not m:
        return None
    hour, minute, text = int(m.group(1)), int(m.group(2)), m.group(3).strip()
    if not (0 <= hour <= 23 and 0 <= minute <= 59) or not text:
        return None
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target, text

_ID_DATE_POINTS = [
    (100, datetime(2013, 8, 14)),
    (100000000, datetime(2015, 3, 25)),
    (200000000, datetime(2016, 3, 15)),
    (400000000, datetime(2018, 4, 27)),
    (600000000, datetime(2018, 12, 15)),
    (900000000, datetime(2019, 9, 3)),
    (1000000000, datetime(2019, 11, 25)),
    (1500000000, datetime(2021, 8, 15)),
    (2000000000, datetime(2022, 7, 1)),
    (5000000000, datetime(2023, 8, 1)),
    (7000000000, datetime(2024, 6, 1)),
    (8000000000, datetime(2025, 6, 1)),
]

def estimate_account_date(user_id):
    pts = _ID_DATE_POINTS
    if user_id <= pts[0][0]:
        return pts[0][1]
    if user_id >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        id1, d1 = pts[i]
        id2, d2 = pts[i + 1]
        if id1 <= user_id <= id2:
            frac = (user_id - id1) / (id2 - id1)
            delta_days = (d2 - d1).days
            return d1 + timedelta(days=int(delta_days * frac))
    return pts[-1][1]

def format_status(user):
    if user.bot:
        return '—'
    status = user.status
    if status is None:
        return 'скрыт'
    cname = type(status).__name__
    if cname == 'UserStatusOnline':
        return 'в сети'
    if cname == 'UserStatusOffline':
        try:
            return status.was_online.strftime('%d.%m.%Y %H:%M')
        except Exception:
            return 'недавно'
    if cname == 'UserStatusRecently':
        return 'был(а) недавно'
    if cname == 'UserStatusLastWeek':
        return 'был(а) на прошлой неделе'
    if cname == 'UserStatusLastMonth':
        return 'был(а) в прошлом месяце'
    return 'скрыт'

_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.FloorDiv: operator.floordiv,
}
_ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

def _eval_node(node):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError('unsupported constant')
    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_BINOPS:
            raise ValueError('unsupported operator')
        return _ALLOWED_BINOPS[op_type](_eval_node(node.left), _eval_node(node.right))
    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_UNARYOPS:
            raise ValueError('unsupported operator')
        return _ALLOWED_UNARYOPS[op_type](_eval_node(node.operand))
    raise ValueError('unsupported expression')

def safe_calc(expr):
    tree = ast.parse(expr, mode='eval')
    return _eval_node(tree)

_rates_cache = {'ts': None, 'usd': None, 'eur': None}

def get_rates():
    now = datetime.now()
    if _rates_cache['ts'] and (now - _rates_cache['ts']).total_seconds() < 3600:
        return _rates_cache['usd'], _rates_cache['eur']
    resp = requests.get('https://www.cbr-xml-daily.ru/daily_json.js', timeout=5)
    data = resp.json()
    usd = data['Valute']['USD']['Value']
    eur = data['Valute']['EUR']['Value']
    _rates_cache['ts'] = now
    _rates_cache['usd'] = usd
    _rates_cache['eur'] = eur
    return usd, eur

def normalize_currency(token):
    token = token.lower()
    if token.startswith('руб') or token == '₽':
        return 'RUB'
    if token.startswith('доллар') or token in ('usd', '$'):
        return 'USD'
    if token.startswith('евро') or token in ('eur', '€'):
        return 'EUR'
    return None

def convert_currency(amount, src, dst):
    if src == dst:
        return amount
    usd_rate, eur_rate = get_rates()
    rates_to_rub = {'USD': usd_rate, 'EUR': eur_rate, 'RUB': 1.0}
    amount_in_rub = amount * rates_to_rub[src]
    if dst == 'RUB':
        return amount_in_rub
    return amount_in_rub / rates_to_rub[dst]

_CURRENCY_UNIT = {'RUB': 'руб', 'USD': 'долларов', 'EUR': 'евро'}

async def cmd_vanilla_resourcepack(event, client, arg):
    await event.delete()
    m = (Msg()
         .title('Ванильный ресурс пак')
         .field('Игра', 'Minecraft: Bedrock Edition')
         .field('Ссылка', 'https://github.com/ZtechNetwork/MCBVanillaResourcePack'))
    await send(client, event.chat_id, m, link_preview=False)

async def cmd_github(event, client, arg):
    await event.delete()
    m = Msg().title('GitHub').field('Ссылка', 'https://github.com/xf1n3')
    await send(client, event.chat_id, m, link_preview=False)

async def cmd_ping(event, client, arg):
    await event.edit('pong')

async def cmd_qr(event, client, arg):
    link = arg.strip()
    await event.delete()
    if not link:
        return

    img = qrcode.make(link)
    buf = BytesIO()
    img.save(buf, 'PNG')
    buf.seek(0)
    buf.name = 'qrcode.png'

    m = Msg().title('QR-код создан').field('Содержимое', shorten(link, 300), code=True)
    text, entities = m.build()
    await send_file(client, event.chat_id, buf, caption=text, formatting_entities=entities)

async def send_note_content(chat_id, client, note, reply_to=None):
    m = Msg().title(f"Заметка №{note['id']}").quote(note['content']).nl()
    await send(client, chat_id, m, reply_to=reply_to)

async def cmd_note_add(event, client, arg):
    content = arg.strip()
    await event.delete()
    if not content:
        return

    if content.isdigit():
        note = get_note(int(content))
        if note:
            await send_note_content(event.chat_id, client, note)
            return

    note = add_note(content)
    m = Msg().title('Заметка создана').field('Номер', note['id'])
    await send_temp_message(client, event.chat_id, m)

async def cmd_note_delete(event, client, arg):
    arg = arg.strip()
    await event.delete()
    if not arg.isdigit():
        return
    note = get_note(int(arg))
    if not note:
        return

    m = (Msg()
         .title('Удалить заметку?')
         .field('Номер', note['id'])
         .line('Чтобы подтвердить, ответьте «да» на это сообщение.'))
    sent = await send_temp_message(client, event.chat_id, m)
    pending_deletions[sent.id] = note['id']

async def cmd_note_list(event, client, arg):
    await event.delete()

    m = Msg().title('Список заметок')
    if state['notes']:
        for n in state['notes']:
            preview = ' '.join(n['content'].split()[:2])
            m.bold(f"{n['id']}.").text(f' {preview}').nl()
        m.nl().line('Ответьте номером на это сообщение, чтобы открыть заметку.')
    else:
        m.line('Заметок пока нет.')
    m

    sent = await send(client, event.chat_id, m)
    note_list_message_ids.add(sent.id)

async def schedule_reminder(reminder, client):
    try:
        target = datetime.fromisoformat(reminder['time'])
        delay = (target - datetime.now()).total_seconds()
        if delay > 0:
            await asyncio.sleep(delay)

        if get_reminder(reminder['id']) is None:
            return
        delete_reminder(reminder['id'])
        reminder_tasks.pop(reminder['id'], None)

        m = Msg().title('Напоминание').quote(reminder['text']).nl()
        await send(client, reminder['chat_id'], m)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        print(f'Ошибка напоминания {reminder.get("id")}: {e}')

async def cmd_reminder_add(event, client, arg):
    await event.delete()
    parsed = parse_reminder_time(arg)
    if not parsed:
        return
    target, text_content = parsed

    reminder = add_reminder(event.chat_id, target, text_content)
    reminder_tasks[reminder['id']] = asyncio.create_task(schedule_reminder(reminder, client))

    m = (Msg()
         .title('Напоминание создано')
         .field('Номер', reminder['id'])
         .field('Когда', target.strftime('%d.%m.%Y в %H:%M'))
         .block('Текст', text_content))
    await send_temp_message(client, event.chat_id, m)

async def cmd_reminder_delete(event, client, arg):
    arg = arg.strip()
    await event.delete()
    if not arg.isdigit():
        return
    reminder = get_reminder(int(arg))
    if not reminder:
        return

    m = (Msg()
         .title('Удалить напоминание?')
         .field('Номер', reminder['id'])
         .line('Чтобы подтвердить, ответьте «да» на это сообщение.'))
    sent = await send_temp_message(client, event.chat_id, m)
    pending_reminder_deletions[sent.id] = reminder['id']

async def cmd_reminder_list(event, client, arg):
    await event.delete()

    m = Msg().title('Список напоминаний')
    if rstate['reminders']:
        for r in sorted(rstate['reminders'], key=lambda x: x['time']):
            dt = datetime.fromisoformat(r['time'])
            preview = ' '.join(r['text'].split()[:4])
            m.bold(f"{r['id']}.").text(f" {dt.strftime('%d.%m %H:%M')} — {preview}").nl()
    else:
        m.line('Напоминаний пока нет.')
    m

    await send(client, event.chat_id, m)

async def run_timer(chat_id, end, client):
    try:
        delay = (end - datetime.now()).total_seconds()
        if delay > 0:
            await asyncio.sleep(delay)
        active_timers.pop(chat_id, None)
        await send(client, chat_id, Msg().title('Таймер окончен', sep=False))
    except asyncio.CancelledError:
        pass

async def cmd_timer(event, client, arg):
    await event.delete()
    chat_id = event.chat_id

    if chat_id in active_timers:
        remaining = (active_timers[chat_id]['end'] - datetime.now()).total_seconds()
        m = (Msg()
             .title('Таймер активен')
             .field('Осталось', format_duration(max(remaining, 0))))
        await send(client, chat_id, m)
        return

    seconds = parse_duration(arg)
    if seconds is None:
        return

    end = datetime.now() + timedelta(seconds=seconds)
    task = asyncio.create_task(run_timer(chat_id, end, client))
    active_timers[chat_id] = {'end': end, 'task': task}

    m = Msg().title('Таймер запущен').field('Длительность', format_duration(seconds))
    await send_temp_message(client, chat_id, m)

async def cmd_timer_stop(event, client, arg):
    await event.delete()
    chat_id = event.chat_id
    timer = active_timers.pop(chat_id, None)
    if not timer:
        return
    timer['task'].cancel()

    await send_temp_message(client, chat_id, Msg().title('Таймер остановлен', sep=False))

async def cmd_buffer_add(event, client, arg):
    content = arg.strip()
    await event.delete()
    if not content:
        return

    item = add_buffer_item(content)
    m = Msg().title('Сохранено в буфере обмена').field('Номер', item['id'])
    await send_temp_message(client, event.chat_id, m)

async def cmd_buffer_delete(event, client, arg):
    arg = arg.strip()
    await event.delete()
    if not arg.isdigit():
        return
    item = get_buffer_item(int(arg))
    if not item:
        return

    m = (Msg()
         .title('Удалить из буфера обмена?')
         .field('Номер', item['id'])
         .line('Чтобы подтвердить, ответьте «да» на это сообщение.'))
    sent = await send_temp_message(client, event.chat_id, m)
    pending_buffer_deletions[sent.id] = item['id']

async def cmd_buffer_list(event, client, arg):
    await event.delete()

    m = Msg().title('Буфер обмена')
    if buffer_state['items']:
        for it in buffer_state['items']:
            m.bold(f"{it['id']}.").text(' ').code(it['text']).nl()
        m.nl().line('Нажмите на текст, чтобы скопировать.')
    else:
        m.line('Буфер пуст.')
    m

    await send(client, event.chat_id, m)

async def cmd_user(event, client, arg):
    await event.delete()

    reply = await event.get_reply_message()
    target_id = reply.sender_id if reply and reply.sender_id else event.sender_id

    try:
        full = await client(GetFullUserRequest(target_id))
    except Exception:
        return

    user = full.users[0]
    about = full.full_user.about or ''
    common = full.full_user.common_chats_count

    username = f"@{user.username}" if user.username else '—'
    name = ' '.join(filter(None, [user.first_name, user.last_name])) or '—'
    created = estimate_account_date(user.id).strftime('%d.%m.%Y') + ' (примерно)'
    premium = 'да' if getattr(user, 'premium', False) else 'нет'
    is_bot = 'да' if user.bot else 'нет'

    m = (Msg()
         .title('Информация о пользователе')
         .field('Имя', name)
         .field('Юзернейм', username)
         .field('ID', user.id, code=True)
         .field('Аккаунт создан', created)
         .nl()
         .field('Premium', premium)
         .field('Бот', is_bot)
         .field('Статус', format_status(user))
         .field('Общих чатов', common))
    if about:
        m.nl().block('О себе', about)
    m

    await send(client, event.chat_id, m)

def _translate_fail_msg():
    return (Msg()
            .title('Перевод не удался')
            .line('Поддерживаются только русский и английский языки.'))

async def cmd_translate(event, client, arg):
    text_in = arg.strip()
    await event.delete()
    if not text_in:
        return

    try:
        lang = detect(text_in)
    except Exception:
        lang = None

    if lang not in ('en', 'ru'):
        await send(client, event.chat_id, _translate_fail_msg())
        return

    target = 'ru' if lang == 'en' else 'en'
    try:
        translated = await asyncio.to_thread(
            GoogleTranslator(source=lang, target=target).translate, text_in
        )
    except Exception:
        translated = None

    if not translated:
        await send(client, event.chat_id, _translate_fail_msg())
        return

    direction = f'{lang.upper()} → {target.upper()}'
    m = (Msg()
         .title(f'Перевод  ({direction})')
         .block('Оригинал', text_in)
         .block('Перевод', translated))
    await send(client, event.chat_id, m)

async def cmd_calc(event, client, arg):
    expr = arg.strip()
    await event.delete()
    if not expr:
        return

    try:
        result = safe_calc(expr)
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        result_str = str(result)
    except Exception:
        result_str = 'ошибка в выражении'

    m = (Msg()
         .title('Калькулятор')
         .field('Выражение', expr, code=True)
         .field('Результат', result_str, code=True))
    await send(client, event.chat_id, m)

async def cmd_convert(event, client, arg):
    await event.delete()
    m = re.match(r'^([\d.,]+)\s*([a-zа-яё$€]+)\s+(?:в|to)?\s*([a-zа-яё$€]+)$', arg.strip(), re.IGNORECASE)
    if not m:
        return

    amount_str, cur1_raw, cur2_raw = m.groups()
    try:
        amount = float(amount_str.replace(',', '.'))
    except ValueError:
        return

    src = normalize_currency(cur1_raw)
    dst = normalize_currency(cur2_raw)
    if not src or not dst:
        return

    try:
        result = await asyncio.to_thread(convert_currency, amount, src, dst)
    except Exception:
        return

    msg = (Msg()
           .title('Конвертер валют')
           .field('Запрос', arg.strip())
           .field('Результат', f"{result:.2f} {_CURRENCY_UNIT[dst]}", code=True))
    await send(client, event.chat_id, msg)

async def cmd_date(event, client, arg):
    await event.delete()
    now = datetime.now()

    m = (Msg()
         .title('Сегодня')
         .field('Дата', now.strftime('%d.%m.%Y'))
         .field('День недели', WEEKDAYS[now.weekday()]))
    await send(client, event.chat_id, m)

async def cmd_random(event, client, arg):
    await event.delete()
    m = re.match(r'^(-?\d+)\s*-\s*(-?\d+)$', arg.strip())
    if not m:
        return
    a, b = int(m.group(1)), int(m.group(2))
    if a > b:
        a, b = b, a
    number = random.randint(a, b)

    msg = (Msg()
           .title('Случайное число')
           .field('Диапазон', f'{a} … {b}')
           .field('Выпало', number, code=True))
    await send(client, event.chat_id, msg)

async def cmd_random_choice(event, client, arg):
    await event.delete()
    options = [o.strip() for o in arg.split('/') if o.strip()]
    if not options:
        return
    chosen = random.choice(options)

    m = (Msg()
         .title('Случайный выбор')
         .field('Варианты', ', '.join(options))
         .field('Выбрано', chosen, code=True))
    await send(client, event.chat_id, m)

async def cmd_clip(event, client, arg):
    reply = await event.get_reply_message() if event.is_reply else None
    content = (reply.raw_text or '') if reply else arg.strip()
    await event.delete()
    if not content:
        await send_temp_message(client, event.chat_id,
                                error_msg('Ответь на текст или напиши его после .clip'))
        return
    clip_state['text'] = content
    save_json_state(CLIP_FILE, clip_state)
    await send_temp_message(client, event.chat_id,
                            Msg().title('Буфер сохранён').field('Символов', len(content)))

async def cmd_paste(event, client, arg):
    await event.delete()
    content = clip_state.get('text', '')
    if not content:
        await send_temp_message(client, event.chat_id, error_msg('Буфер пуст. Используй .clip'))
        return
    chunks = [content[i:i + 3900] for i in range(0, len(content), 3900)]
    for chunk in chunks:
        await send(client, event.chat_id, Msg().quote(chunk).nl())

async def cmd_note(event, client, arg):
    sub, _, rest = arg.strip().partition(' ')
    sub = sub.lower()
    if sub in ('add', 'добавить'):
        reply = await event.get_reply_message() if event.is_reply else None
        content = (reply.raw_text or '') if reply else rest.strip()
        await event.delete()
        if not content:
            await send_temp_message(client, event.chat_id,
                                    error_msg('Использование: .note add текст или ответь на сообщение'))
            return
        note = add_note(content)
        await send_temp_message(client, event.chat_id,
                                Msg().title('Заметка создана').field('Номер', note['id']))
        return
    if sub in ('list', 'список'):
        await cmd_note_list(event, client, '')
        return
    if sub in ('del', 'delete', 'удалить'):
        await cmd_note_delete(event, client, rest)
        return
    if sub in ('get', 'show', 'открыть'):
        await event.delete()
        if not rest.strip().isdigit():
            await send_temp_message(client, event.chat_id, error_msg('Укажи номер заметки: .note get 3'))
            return
        note = get_note(int(rest.strip()))
        if not note:
            await send_temp_message(client, event.chat_id, error_msg('Заметка не найдена'))
            return
        await send_note_content(event.chat_id, client, note)
        return
    if arg.strip().isdigit():
        await cmd_note_add(event, client, arg.strip())
        return
    await event.delete()
    await send_temp_message(client, event.chat_id,
                            error_msg('Формат: .note add текст / .note get номер / .note list / .note del номер'))

async def cmd_tr(event, client, arg):
    reply = await event.get_reply_message() if event.is_reply else None
    raw = (reply.raw_text or '') if reply else ''
    pieces = arg.strip().split(maxsplit=1)
    target = 'auto'
    text_in = raw or arg.strip()
    known_targets = {'ru', 'en', 'de', 'fr', 'es', 'it', 'pt', 'tr', 'uk', 'zh-cn', 'ja', 'ko', 'ar', 'kk', 'ky'}
    if pieces and pieces[0].lower() in known_targets:
        target = pieces[0].lower()
        if not raw:
            text_in = pieces[1] if len(pieces) > 1 else ''
    await event.delete()
    if not text_in:
        await send_temp_message(client, event.chat_id,
                                error_msg('Ответь на текст или используй .tr [язык] текст'))
        return
    try:
        source = detect(text_in)
    except Exception:
        source = 'unknown'
    if target == 'auto':
        target = 'en' if source == 'ru' else 'ru'
    if target == 'zh-cn':
        target = 'zh-CN'
    if source == target:
        translated = text_in
    else:
        translated = None
        
        try:
            translator_source = source if source not in ('unknown', 'auto') else 'auto'
            translated = await asyncio.to_thread(
                GoogleTranslator(source=translator_source, target=target).translate, text_in
            )
        except Exception as exc:
            print(f'Ошибка .tr / GoogleTranslator: {type(exc).__name__}: {exc}')
        if not translated:
            try:
                import aiohttp
                async with aiohttp.ClientSession(headers={'User-Agent': 'xfinww-userbot/1.0'}) as session:
                    async with session.get(
                        'https://api.mymemory.translated.net/get',
                        params={'q': text_in[:450], 'langpair': f'{source if source not in ("unknown", "auto") else "en"}|{target}'},
                        timeout=aiohttp.ClientTimeout(total=15)
                    ) as response:
                        payload = await response.json(content_type=None)
                        if response.status == 200 and payload.get('responseStatus') == 200:
                            translated = payload.get('responseData', {}).get('translatedText')
            except Exception as exc:
                print(f'Ошибка .tr / MyMemory: {type(exc).__name__}: {exc}')
    if not translated:
        await send(client, event.chat_id, error_msg('Перевод не удался. Проверь код языка и повтори.'))
        return
    m = (Msg().title(f'Перевод ({source.upper()} → {target.upper()})')
         .block('Оригинал', shorten(text_in, 1800))
         .block('Перевод', shorten(translated, 1800)))
    await send(client, event.chat_id, m)

def _allowed_video_url(url):
    parsed = urlparse(url.strip())
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        return False
    host = parsed.hostname.lower().split(':')[0]
    allowed = ('youtube.com', 'youtu.be', 'tiktok.com', 'instagram.com', 'pinterest.com', 'pin.it')
    return any(host == domain or host.endswith('.' + domain) for domain in allowed)

async def cmd_video(event, client, arg):
    url = arg.strip()
    await event.delete()
    if not _allowed_video_url(url):
        await send_temp_message(client, event.chat_id,
                                error_msg('Поддерживаются ссылки YouTube, TikTok, Instagram и Pinterest.'))
        return
    progress = await send(client, event.chat_id, Msg().title('Загрузка видео', sep=False).line('Подготавливаю файл…'))
    path = None
    try:
        def download():
            import yt_dlp
            options = {
                'format': 'bv*+ba/b',
                'merge_output_format': 'mp4',
                'outtmpl': os.path.join(TMP_DIR, f'video_{event.id}.%(ext)s'),
                'noplaylist': True,
                'quiet': True,
                'no_warnings': True,
                'max_filesize': MAX_DOWNLOAD_MB * 1024 * 1024,
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])
            matches = [p for p in Path(TMP_DIR).glob(f'video_{event.id}.*') if p.is_file()]
            if not matches:
                raise RuntimeError('Загрузчик не создал видеофайл')
            found = max(matches, key=lambda p: p.stat().st_size)
            if found.stat().st_size > MAX_DOWNLOAD_MB * 1024 * 1024:
                raise ValueError(f'Видео больше лимита {MAX_DOWNLOAD_MB} МБ')
            return str(found)
        path = await asyncio.to_thread(download)
        await send_file(client, event.chat_id, path, caption='Видео загружено', reply_to=progress.id,
                               supports_streaming=True)
    except Exception as exc:
        await send(client, event.chat_id, error_msg(f'Не удалось скачать видео: {type(exc).__name__}'))
    finally:
        if path:
            Path(path).unlink(missing_ok=True)
        for candidate in Path(TMP_DIR).glob(f'video_{event.id}.*'):
            candidate.unlink(missing_ok=True)
        try:
            await client.delete_messages(event.chat_id, progress.id)
        except Exception:
            pass

async def _download_replied_media(event):
    if not event.is_reply:
        raise ValueError('Ответь командой на фото, видео или аудио')
    message = await event.get_reply_message()
    if not message or not message.media:
        raise ValueError('В сообщении нет медиафайла')
    path = await client.download_media(message, file=TMP_DIR)
    if not path:
        raise RuntimeError('Не удалось скачать медиафайл')
    if os.path.getsize(path) > MAX_DOWNLOAD_MB * 1024 * 1024:
        Path(path).unlink(missing_ok=True)
        raise ValueError(f'Файл больше лимита {MAX_DOWNLOAD_MB} МБ')
    return path

async def cmd_media_convert(event, client, mode):
    await event.delete()
    status = await send(client, event.chat_id,
                        Msg().title('Обработка файла', sep=False).line('Скачиваю вложение…'))
    source_path = None
    output_path = None
    try:
        source_path = await _download_replied_media(event)
        if mode == 'text':
            def transcribe():
                from faster_whisper import WhisperModel
                model = WhisperModel('small', device='cpu', compute_type='int8')
                segments, info = model.transcribe(source_path, vad_filter=True)
                return ' '.join(segment.text.strip() for segment in segments).strip(), info.language
            result, language = await asyncio.to_thread(transcribe)
            if not result:
                raise RuntimeError('Речь не распознана')
            await send(client, event.chat_id,
                       Msg().title('Расшифровка').field('Язык', language)
                       .block('Текст', shorten(result, 3000)), reply_to=status.id)
        elif mode == 'mp3':
            output_path = os.path.join(TMP_DIR, f'audio_{event.id}.mp3')
            await asyncio.to_thread(
                subprocess.run,
                ['ffmpeg', '-y', '-i', source_path, '-vn', '-codec:a', 'libmp3lame', '-q:a', '2', output_path],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            await send_file(client, event.chat_id, output_path, caption='Аудио MP3', reply_to=status.id)
        elif mode == 'png':
            from PIL import Image
            output_path = os.path.join(TMP_DIR, f'image_{event.id}.png')
            def convert_image():
                with Image.open(source_path) as image:
                    image.convert('RGBA').save(output_path, 'PNG')
            await asyncio.to_thread(convert_image)
            await send_file(client, event.chat_id, output_path, caption='Изображение PNG', reply_to=status.id)
    except Exception as exc:
        await send(client, event.chat_id,
                   error_msg(f'Не удалось обработать файл: {str(exc)[:180]}'), reply_to=status.id)
    finally:
        for path in (source_path, output_path):
            if path:
                Path(path).unlink(missing_ok=True)
        try:
            await client.delete_messages(event.chat_id, status.id)
        except Exception:
            pass

async def cmd_afk(event, client, arg):
    global AFK_STATE
    value = arg.strip()
    if value.lower() in ('off', 'stop', 'выкл', 'нет'):
        AFK_STATE = None
        AFK_REPLIED.clear()
        await event.delete()
        await send_temp_message(client, event.chat_id, Msg().title('Режим AFK выключен', sep=False))
        return
    AFK_STATE = {'reason': value or 'Не у компьютера', 'since': datetime.now(), 'counts': Counter()}
    AFK_REPLIED.clear()
    await event.delete()
    await send_temp_message(client, event.chat_id,
                            Msg().title('Режим AFK включён').field('Причина', AFK_STATE['reason']))

async def cmd_watch(event, client, arg):
    global watch_words
    sub, _, word = arg.strip().partition(' ')
    sub = sub.lower()
    word = word.strip()
    if sub in ('add', 'добавить') and word:
        watch_words.add(word)
        watch_state['words'] = sorted(watch_words, key=str.casefold)
        save_json_state(WATCH_FILE, watch_state)
        result = Msg().title('Слово добавлено').field('Слово', word)
    elif sub in ('del', 'delete', 'удалить') and word:
        found = next((w for w in watch_words if w.casefold() == word.casefold()), None)
        if found is None:
            result = error_msg('Такого слова нет в списке')
        else:
            watch_words.remove(found)
            watch_state['words'] = sorted(watch_words, key=str.casefold)
            save_json_state(WATCH_FILE, watch_state)
            result = Msg().title('Слово удалено').field('Слово', found)
    elif sub in ('list', 'список'):
        result = Msg().title('Слова для отслеживания')
        if watch_words:
            for item in sorted(watch_words, key=str.casefold):
                result.line('• ' + item)
        else:
            result.line('Список пуст.')
    else:
        result = error_msg('Формат: .watch add слово / .watch del слово / .watch list')
    await event.delete()
    await send(client, event.chat_id, result)

async def cmd_autopost(event, client, arg):
    chat_id = event.chat_id
    value = arg.strip()
    await event.delete()
    if value.lower() in ('stop', 'off', 'стоп', 'выкл'):
        task = autopost_tasks.pop(chat_id, None)
        if task:
            task.cancel()
            await send_temp_message(client, chat_id, Msg().title('Автопостинг остановлен', sep=False))
        else:
            await send_temp_message(client, chat_id, error_msg('В этом чате автопостинг не запущен'))
        return
    if value.lower().startswith('test '):
        test_parts = value.split(maxsplit=2)
        if len(test_parts) != 3 or not test_parts[1].isdigit() or not test_parts[2].strip():
            await send_temp_message(client, chat_id, error_msg('Формат теста: .autopost test 10 текст (интервал в секундах, минимум 5)'))
            return
        seconds = int(test_parts[1])
        if not 5 <= seconds <= 300:
            await send_temp_message(client, chat_id, error_msg('Тестовый интервал должен быть от 5 до 300 секунд'))
            return
        previous = autopost_tasks.pop(chat_id, None)
        if previous:
            previous.cancel()
        test_text = test_parts[2].strip()
        async def test_loop():
            try:
                while True:
                    await asyncio.sleep(seconds)
                    await send(client, chat_id, Msg().text(test_text))
            except asyncio.CancelledError:
                raise
        autopost_tasks[chat_id] = asyncio.create_task(test_loop())
        await send_temp_message(client, chat_id, Msg().title('Тест автопостинга запущен')
                                 .field('Интервал', f'{seconds} секунд')
                                 .field('Остановка', '.autopost stop'))
        return
    pieces = value.split(maxsplit=1)
    if len(pieces) != 2 or not pieces[0].isdigit():
        await send_temp_message(client, chat_id,
                                error_msg('Формат: .autopost 30 текст (минимум 30 минут) или .autopost stop'))
        return
    minutes = int(pieces[0])
    text_content = pieces[1].strip()
    if minutes < AUTPOST_MIN_MINUTES or minutes > 1440 or not text_content:
        await send_temp_message(client, chat_id,
                                error_msg('Интервал должен быть от 30 до 1440 минут, текст обязателен'))
        return
    previous = autopost_tasks.pop(chat_id, None)
    if previous:
        previous.cancel()

    async def loop():
        try:
            while True:
                await asyncio.sleep(minutes * 60)
                await send(client, chat_id, Msg().text(text_content))
        except asyncio.CancelledError:
            raise

    autopost_tasks[chat_id] = asyncio.create_task(loop())
    await send_temp_message(client, chat_id,
                            Msg().title('Автопостинг запущен')
                            .field('Интервал', f'{minutes} минут')
                            .field('Остановка', '.autopost stop'))

async def _safe_public_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('Нужна полная ссылка http:// или https://')
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80),
            type=socket.SOCK_STREAM
        )
    except OSError as exc:
        raise ValueError('Не удалось определить адрес сайта') from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ValueError('Локальные и приватные адреса запрещены')

async def cmd_web(event, client, arg):
    url = arg.strip()
    await event.delete()
    try:
        await _safe_public_url(url)
    except Exception as exc:
        await send_temp_message(client, event.chat_id, error_msg(str(exc)))
        return
    status = await send(client, event.chat_id,
                        Msg().title('Скриншот сайта', sep=False).line('Открываю страницу…'))
    output = Path(TMP_DIR) / f'web_{event.id}.png'
    try:
        from playwright.async_api import async_playwright
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            page = await browser.new_page(viewport={'width': 1366, 'height': 768})
            async def route_guard(route):
                try:
                    await _safe_public_url(route.request.url)
                    await route.continue_()
                except Exception:
                    await route.abort()
            await page.route('**/*', route_guard)
            try:
                await page.goto(url, wait_until='domcontentloaded', timeout=30000)
                await page.screenshot(path=str(output), full_page=False)
            finally:
                await browser.close()
        await send_file(client, event.chat_id, str(output), caption='Скриншот страницы', reply_to=status.id)
    except Exception as exc:
        await send(client, event.chat_id,
                   error_msg(f'Не удалось сделать скриншот: {type(exc).__name__}'), reply_to=status.id)
    finally:
        output.unlink(missing_ok=True)
        try:
            await client.delete_messages(event.chat_id, status.id)
        except Exception:
            pass

async def cmd_info(event, client, arg):
    reply = await event.get_reply_message() if event.is_reply else None
    try:
        if reply and reply.sender_id:
            target = await client.get_entity(reply.sender_id)
        elif arg.strip():
            target = await client.get_entity(arg.strip())
        else:
            target = await client.get_me()
        about = '—'
        common = '—'
        if getattr(target, 'bot', False) is False and hasattr(target, 'first_name'):
            try:
                full = await client(GetFullUserRequest(target.id))
                about = full.full_user.about or '—'
                common = full.full_user.common_chats_count
            except Exception:
                pass
        name = ' '.join(filter(None, [getattr(target, 'first_name', None),
                                      getattr(target, 'last_name', None)])) or getattr(target, 'title', '—')
        username = '@' + target.username if getattr(target, 'username', None) else '—'
        m = (Msg().title('Информация')
             .field('Имя', name)
             .field('Username', username)
             .field('ID', target.id, code=True)
             .field('Бот', 'да' if getattr(target, 'bot', False) else 'нет')
             .field('Статус', format_status(target) if hasattr(target, 'status') else '—')
             .field('Общих чатов', common))
        if about != '—':
            m.nl().block('О себе', shorten(about, 1000))
        await event.delete()
        await send(client, event.chat_id, m)
    except Exception as exc:
        await event.delete()
        await send_temp_message(client, event.chat_id, error_msg(f'Не удалось получить информацию: {type(exc).__name__}'))

async def cmd_stat(event, client, arg):
    counts = Counter()
    async for message in client.iter_messages(event.chat_id, limit=500):
        if message.sender_id:
            counts[message.sender_id] += 1
    rows = [[sender_id, count] for sender_id, count in counts.most_common(10)] or [['—', 0]]
    dialogs = Counter()
    async for dialog in client.iter_dialogs():
        entity = dialog.entity
        if getattr(entity, 'bot', False):
            kind = 'Боты'
        elif dialog.is_user:
            kind = 'Личные'
        elif dialog.is_group:
            kind = 'Группы'
        else:
            kind = 'Каналы'
        dialogs[kind] += 1
    m = Msg().title('Статистика чата').line('Последние 500 сообщений:')
    for sender_id, count in rows:
        m.line(f'{sender_id}: {count}')
    m.nl().bold('Диалоги аккаунта').nl()
    for kind, count in dialogs.items():
        m.line(f'{kind}: {count}')
    await event.delete()
    await send(client, event.chat_id, m)

async def cmd_wiki(event, client, arg):
    term = arg.strip()
    await event.delete()
    if not term:
        await send_temp_message(client, event.chat_id, error_msg('Использование: .wiki тема'))
        return
    try:
        import aiohttp
        headers = {'User-Agent': 'xfinww-userbot/1.0 (Wikipedia summary lookup)'}
        timeout = aiohttp.ClientTimeout(total=18)
        data = None
        async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
            
            url = 'https://ru.wikipedia.org/api/rest_v1/page/summary/' + quote(term.replace(' ', '_'), safe='')
            try:
                async with session.get(url) as response:
                    if response.status == 200:
                        candidate = await response.json(content_type=None)
                        if isinstance(candidate, dict) and candidate.get('extract'):
                            data = candidate
            except Exception as exc:
                print(f'Wiki REST fallback: {type(exc).__name__}: {exc}')

            
            if data is None:
                params = {
                    'action': 'query', 'format': 'json', 'formatversion': 2,
                    'prop': 'extracts|info', 'exintro': 1, 'explaintext': 1,
                    'redirects': 1, 'inprop': 'url', 'titles': term,
                }
                async with session.get('https://ru.wikipedia.org/w/api.php', params=params) as response:
                    payload = await response.json(content_type=None)
                    if response.status != 200:
                        raise RuntimeError(f'Wikipedia HTTP {response.status}')
                pages = payload.get('query', {}).get('pages', [])
                if not pages or pages[0].get('missing') or not pages[0].get('extract'):
                    
                    search_params = {'action': 'query', 'format': 'json', 'list': 'search', 'srsearch': term, 'srlimit': 1}
                    async with session.get('https://ru.wikipedia.org/w/api.php', params=search_params) as response:
                        search_data = await response.json(content_type=None)
                    hits = search_data.get('query', {}).get('search', [])
                    if hits:
                        params['titles'] = hits[0]['title']
                        async with session.get('https://ru.wikipedia.org/w/api.php', params=params) as response:
                            payload = await response.json(content_type=None)
                        pages = payload.get('query', {}).get('pages', [])
                if not pages or pages[0].get('missing') or not pages[0].get('extract'):
                    raise LookupError('Статья не найдена или у неё нет краткого описания')
                page = pages[0]
                data = {
                    'title': page.get('title', term),
                    'extract': page.get('extract', ''),
                    'content_urls': {'desktop': {'page': page.get('fullurl', 'https://ru.wikipedia.org/wiki/' + quote(page.get('title', term).replace(' ', '_')))}}
                }

        extract = data.get('extract') or 'Краткое описание отсутствует'
        page_url = data.get('content_urls', {}).get('desktop', {}).get('page', '—')
        m = (Msg().title('Википедия')
             .field('Тема', data.get('title', term))
             .block('Кратко', shorten(extract, 2500))
             .field('Ссылка', page_url))
        await send(client, event.chat_id, m, link_preview=False)
    except Exception as exc:
        print(f'Ошибка .wiki: {type(exc).__name__}: {exc}')
        await send(client, event.chat_id, error_msg(f'Не удалось получить статью: {type(exc).__name__}. Попробуй другое название.'))

async def cmd_weather(event, client, arg):
    city = arg.strip()
    await event.delete()
    if not city:
        await send_temp_message(client, event.chat_id, error_msg('Использование: .weather Бишкек'))
        return
    try:
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.get('https://geocoding-api.open-meteo.com/v1/search',
                                   params={'name': city, 'count': 1, 'language': 'ru', 'format': 'json'},
                                   timeout=15) as response:
                geo = await response.json()
            results = geo.get('results') or []
            if not results:
                raise ValueError('Город не найден')
            place = results[0]
            async with session.get('https://api.open-meteo.com/v1/forecast',
                                   params={'latitude': place['latitude'], 'longitude': place['longitude'],
                                           'current': 'temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m',
                                           'timezone': 'auto'}, timeout=15) as response:
                data = await response.json()
        current = data.get('current', {})
        m = (Msg().title('Погода')
             .field('Город', f"{place['name']}, {place.get('country', '')}")
             .field('Температура', f"{current.get('temperature_2m', '—')} °C")
             .field('Ощущается', f"{current.get('apparent_temperature', '—')} °C")
             .field('Влажность', f"{current.get('relative_humidity_2m', '—')}%")
             .field('Ветер', f"{current.get('wind_speed_10m', '—')} км/ч"))
        await send(client, event.chat_id, m)
    except Exception as exc:
        await send(client, event.chat_id, error_msg(f'Не удалось получить погоду: {str(exc)[:160]}'))

async def incoming_extra_handler(event):
    global AFK_STATE
    if OWNER_ID is None or event.sender_id == OWNER_ID:
        return
    message_text = event.raw_text or ''
    if watch_words and message_text:
        lowered = message_text.casefold()
        hits = [word for word in watch_words if word.casefold() in lowered]
        if hits:
            try:
                chat = await event.get_chat()
                source = getattr(chat, 'title', None) or getattr(chat, 'username', None) or str(event.chat_id)
                forwarded_text = event.raw_text or ''
                _remember_auto_outgoing(forwarded_text)
                await client.forward_messages('me', event.message)
                await send(client, 'me',
                           Msg().title('Совпадение по отслеживанию')
                           .field('Слова', ', '.join(hits))
                           .field('Источник', source)
                           .field('ID чата', event.chat_id))
            except Exception as exc:
                print(f'watch handler error: {exc}')
    if AFK_STATE and event.is_private:
        AFK_STATE['counts'][str(event.sender_id)] += 1
        if event.sender_id not in AFK_REPLIED:
            AFK_REPLIED.add(event.sender_id)
            elapsed = int((datetime.now() - AFK_STATE['since']).total_seconds() // 60)
            
            
            await send(
                client, event.chat_id,
                Msg().title('Сейчас нет на связи')
                .field('Причина', AFK_STATE['reason'])
                .field('Отсутствую', f'{elapsed} мин.'),
                reply_to=event.id
            )

async def outgoing_extra_handler(event):
    global AFK_STATE
    raw_out = event.raw_text or ''
    if _consume_auto_outgoing(raw_out):
        return
    text_out = raw_out.strip().lower()
    if not AFK_STATE or text_out.startswith('.afk'):
        return
    summary = sorted(AFK_STATE['counts'].items(), key=lambda item: item[1], reverse=True)
    m = Msg().title('Режим AFK завершён')
    if summary:
        for sender_id, count in summary[:15]:
            m.line(f'{sender_id}: {count} сообщений')
    else:
        m.line('Новых личных сообщений не было.')
    AFK_STATE = None
    AFK_REPLIED.clear()
    try:
        await send(client, 'me', m)
    except Exception as exc:
        print(f'AFK summary error: {exc}')

HELP_SECTIONS = [
    ('Разное', [
        ('.ванилларесурспак', 'Ссылка на ванильный ресурс пак для Minecraft: Bedrock Edition', None),
        ('.гитхаб', 'Ссылка на GitHub', None),
        ('.qr <ссылка>', 'Создаёт QR-код', '.qr https://example.com'),
        ('.перевести <текст>', 'Перевод с русского на английский и наоборот', '.перевести hello world'),
        ('.кальк <выражение>', 'Калькулятор: + - * / и скобки', '.кальк (2+10)/2*10'),
        ('.конверт <сумма><валюта> в <валюта>', 'Конвертер валют: рубли, доллары, евро', '.конверт 100руб в долларах'),
        ('.дата', 'Сегодняшняя дата', None),
        ('.рандом <от>-<до>', 'Случайное число', '.рандом 20-70'),
        ('.выборрандом <вариант1>/<вариант2>/...', 'Случайный выбор', '.выборрандом пицца/суши/бургер'),
        ('.юзер', 'Информация о пользователе. Ответьте командой на его сообщение; без ответа покажет вас', None),
    ]),
    ('Заметки', [
        ('.заметка <текст>', 'Создать заметку', '.заметка купить молоко'),
        ('.заметка <номер>', 'Открыть заметку по номеру', '.заметка 3'),
        ('.удалитьзаметку <номер>', 'Удалить заметку (с подтверждением)', '.удалитьзаметку 3'),
        ('.листзаметок', 'Список всех заметок', None),
    ]),
    ('Напоминания и таймер', [
        ('.напомни <время> <текст>', 'Напоминание на указанное время', '.напомни 20:00 позвонить маме'),
        ('.удалитьнапоминание <номер>', 'Удалить напоминание (с подтверждением)', '.удалитьнапоминание 2'),
        ('.листнапоминаний', 'Список всех напоминаний', None),
        ('.таймер <время>', 'Запустить таймер. Повторная команда покажет остаток', '.таймер 20минут'),
        ('.остановитьтаймер', 'Остановить активный таймер в чате', None),
    ]),
    ('Буфер обмена', [
        ('.буферсохранить <текст>', 'Сохранить текст', '.буферсохранить мой email'),
        ('.буферудалить <номер>', 'Удалить текст из буфера (с подтверждением)', '.буферудалить 1'),
        ('.буфер', 'Показать сохранённые тексты. Нажатие на текст копирует его', None),
    ]),
    ('Дополнительно', [
        ('.clip', 'Сохранить текст из ответа или аргумента в быстрый буфер', '.clip'),
        ('.paste', 'Отправить сохранённый быстрый буфер', None),
        ('.note add/get/list/del', 'Управление заметками по номеру', '.note add текст'),
        ('.tr [язык] текст', 'Перевод текста или сообщения в ответе', '.tr en привет'),
        ('.video URL', 'Скачать видео с YouTube, TikTok, Instagram или Pinterest', '.video https://youtu.be/...'),
        ('.text / .mp3 / .png', 'Расшифровать речь, извлечь MP3 или конвертировать изображение; ответьте на файл', None),
        ('.afk [причина] / .afk off', 'Режим отсутствия с автоответом в личке', '.afk отошёл'),
        ('.watch add/del/list', 'Пересылать совпавшие входящие сообщения в Избранное', '.watch add важное'),
        ('.autopost 30 текст / stop', 'Повторять сообщение в текущем чате с интервалом от 30 минут', '.autopost 60 напоминание'),
        ('.web URL', 'Сделать скриншот публичной веб-страницы', '.web https://example.com'),
        ('.info [username]', 'Информация о пользователе или ответ на его сообщение', '.info @username'),
        ('.stat', 'Статистика последних 500 сообщений текущего чата', None),
        ('.wiki тема', 'Краткая справка из русской Википедии', '.wiki Python'),
        ('.weather город', 'Текущая погода', '.weather Бишкек'),
        ('.git', 'Ссылка на GitHub', None),
        ('.timer 10m', 'Таймер; поддерживаются секунды, минуты, часы и дни', '.timer 10m'),
        ('.rand 1-100', 'Случайное число или выбор из вариантов', '.rand 1-100'),
    ]),
    ('Локальный ИИ', [
        ('.ai <текст>', 'Отправить запрос локальной языковой модели', '.ai сколько будет 2+2'),
        ('.ai on / off', 'Запустить или полностью остановить локальный AI-сервер', '.ai on'),
        ('.ai status', 'Показать состояние ассистента и сервера', None),
        ('.ai models', 'Показать доступные GGUF-модели', None),
        ('.ai model <имя.gguf>', 'Выбрать модель и перезапустить управляемый сервер', '.ai model model.gguf'),
        ('.ai reset', 'Очистить историю диалога в текущем чате', None),
    ]),
    ('Служебное', [
        ('.ping', 'Проверка, что юзербот работает', None),
        ('.хелп', 'Этот список команд', None),
    ]),
]

HELP_NOTE = (
    'Временными (удаляются через минуту) являются только служебные сообщения: '
    'подтверждения, уведомления о создании и удалении, ошибки. '
    'Всё остальное (заметки, списки, QR-код, переводы и т.д.) остаётся в чате.'
)

def build_help():
    m = Msg().title('Список команд')
    for section, commands in HELP_SECTIONS:
        m.nl().bold(section.upper()).nl()
        for usage, desc, example in commands:
            m.nl().code(usage).nl().line(desc)
            if example:
                m.italic('Пример: ').code(example).nl()
    m.nl().quote(HELP_NOTE).nl()
    m
    return m

async def cmd_help(event, client, arg):
    await event.delete()
    await send(client, event.chat_id, build_help(), link_preview=False)

COMMANDS = {
    'ванилларесурспак': cmd_vanilla_resourcepack,
    'гитхаб': cmd_github,
    'ping': cmd_ping,
    'ai': AI_ASSISTANT.command,
    'qr': cmd_qr,
    'заметка': cmd_note_add,
    'удалитьзаметку': cmd_note_delete,
    'листзаметок': cmd_note_list,
    'напомни': cmd_reminder_add,
    'удалитьнапоминание': cmd_reminder_delete,
    'листнапоминаний': cmd_reminder_list,
    'таймер': cmd_timer,
    'остановитьтаймер': cmd_timer_stop,
    'буферсохранить': cmd_buffer_add,
    'буферудалить': cmd_buffer_delete,
    'буфер': cmd_buffer_list,
    'юзер': cmd_user,
    'перевести': cmd_translate,
    'кальк': cmd_calc,
    'конверт': cmd_convert,
    'дата': cmd_date,
    'рандом': cmd_random,
    'выборрандом': cmd_random_choice,
    'хелп': cmd_help,
    'clip': cmd_clip,
    'paste': cmd_paste,
    'note': cmd_note,
    'tr': cmd_tr,
    'video': cmd_video,
    'видео': cmd_video,
    'text': lambda event, client, arg: cmd_media_convert(event, client, 'text'),
    'mp3': lambda event, client, arg: cmd_media_convert(event, client, 'mp3'),
    'png': lambda event, client, arg: cmd_media_convert(event, client, 'png'),
    'afk': cmd_afk,
    'watch': cmd_watch,
    'autopost': cmd_autopost,
    'web': cmd_web,
    'info': cmd_info,
    'stat': cmd_stat,
    'wiki': cmd_wiki,
    'weather': cmd_weather,
    'git': cmd_github,
    'timer': cmd_timer,
    'rand': cmd_random,
}

client = TelegramClient(SESSION_NAME, API_ID, API_HASH)

YES_ANSWERS = ('да', 'yes', 'y', '+')

@client.on(events.NewMessage(outgoing=True))
async def handler(event):
    text = event.raw_text or ''

    if event.is_reply:
        replied_id = event.reply_to_msg_id

        if replied_id in pending_deletions:
            note_id = pending_deletions.pop(replied_id)
            answer = text.strip().lower()
            await event.delete()
            await client.delete_messages(event.chat_id, replied_id)
            if answer in YES_ANSWERS:
                delete_note(note_id)
                await send_temp_message(client, event.chat_id, Msg().title('Заметка удалена', sep=False))
            return

        if replied_id in pending_reminder_deletions:
            reminder_id = pending_reminder_deletions.pop(replied_id)
            answer = text.strip().lower()
            await event.delete()
            await client.delete_messages(event.chat_id, replied_id)
            if answer in YES_ANSWERS:
                task = reminder_tasks.pop(reminder_id, None)
                if task:
                    task.cancel()
                delete_reminder(reminder_id)
                await send_temp_message(client, event.chat_id, Msg().title('Напоминание удалено', sep=False))
            return

        if replied_id in pending_buffer_deletions:
            item_id = pending_buffer_deletions.pop(replied_id)
            answer = text.strip().lower()
            await event.delete()
            await client.delete_messages(event.chat_id, replied_id)
            if answer in YES_ANSWERS:
                delete_buffer_item(item_id)
                await send_temp_message(client, event.chat_id, Msg().title('Удалено из буфера обмена', sep=False))
            return

    if not text.startswith(PREFIX):
        return

    rest = text[len(PREFIX):]
    if not rest:
        return

    parts = rest.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1] if len(parts) > 1 else ''

    func = COMMANDS.get(cmd)
    if func:
        try:
            await func(event, client, arg)
        except Exception as e:
            print(f'Ошибка команды .{cmd}: {type(e).__name__}: {e}')
            try:
                await edit_temp(event, client, error_msg(str(e)))
            except Exception:
                pass

@client.on(events.NewMessage)
async def on_note_list_reply(event):
    if OWNER_ID is not None and event.sender_id != OWNER_ID:
        return
    if not event.is_reply:
        return
    if event.reply_to_msg_id not in note_list_message_ids:
        return

    text = (event.raw_text or '').strip()
    if not text.isdigit():
        return

    note = get_note(int(text))
    if not note:
        return

    await send_note_content(event.chat_id, client, note, reply_to=event.id)

async def main():
    global OWNER_ID
    print('Запуск xfinww_userbot...')
    await client.start()
    me = await client.get_me()
    OWNER_ID = me.id

    try:
        await AI_ASSISTANT.start_if_enabled()
    except Exception as exc:
        print(f'Local AI startup error: {type(exc).__name__}: {exc}')

    for reminder in list(rstate['reminders']):
        reminder_tasks[reminder['id']] = asyncio.create_task(schedule_reminder(reminder, client))

    print(f'Юзербот запущен. Владелец: {OWNER_ID}')
    try:
        await client.run_until_disconnected()
    finally:
        await AI_ASSISTANT.shutdown()

@client.on(events.NewMessage(incoming=True))
async def _incoming_extra_event(event):
    try:
        await incoming_extra_handler(event)
    except Exception as exc:
        print(f'Incoming handler error: {exc}')

@client.on(events.NewMessage(outgoing=True))
async def _outgoing_extra_event(event):
    try:
        await outgoing_extra_handler(event)
    except Exception as exc:
        print(f'Outgoing handler error: {exc}')

if __name__ == '__main__':
    client.loop.run_until_complete(main())
