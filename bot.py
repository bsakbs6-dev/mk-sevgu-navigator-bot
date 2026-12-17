from __future__ import annotations

import asyncio
import logging
import os
import sys
from datetime import date, timedelta
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from data import (
    COLLEGE_NAME,
    CONTACTS_TEXT,
    FAQ_ITEMS,
    USEFUL_LINKS,
)
from ocr_helper import extract_date_from_ocr, ocr_image_url
from storage import add_deadline, get_deadlines, remove_deadline
from vk_parser import get_latest_schedule_post

router = Router()


class DeadlineForm(StatesGroup):
    subject = State()
    title = State()
    date = State()


def load_token() -> str:
    token = os.getenv("BOT_TOKEN", "").strip()
    if token:
        return token
    env_path = Path(__file__).parent / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                if key.strip() == "BOT_TOKEN":
                    return value.strip().strip('"').strip("'")
    return ""


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🔄 Замены"), KeyboardButton(text="⏰ Дедлайны")],
            [KeyboardButton(text="🔗 Полезные ссылки"), KeyboardButton(text="📞 Контакты")],
            [KeyboardButton(text="❓ FAQ первокурсника"), KeyboardButton(text="ℹ️ Помощь")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выбери раздел в меню...",
    )


def links_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=title, url=url)] for title, url in USEFUL_LINKS]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def faq_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=question, callback_data=f"faq:{key}")]
        for key, (question, _) in FAQ_ITEMS.items()
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def deadlines_kb(items: list[dict[str, str]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="➕ Добавить дедлайн", callback_data="dl:add")]
    ]
    for item in items:
        short_title = item["title"][:28] + ("…" if len(item["title"]) > 28 else "")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"✅ Выполнил: {short_title}",
                    callback_data=f"dl:del:{item['id']}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def format_deadlines(items: list[dict[str, str]]) -> str:
    if not items:
        return (
            "⏰ <b>Ближайшие дедлайны и зачёты</b>\n\n"
            "У тебя пока нет активных задач - всё сдано! 🎉\n"
            "Нажми кнопку ниже, чтобы добавить новый дедлайн."
        )
    lines = ["⏰ <b>Ближайшие дедлайны и зачёты</b>\n"]
    for idx, item in enumerate(items, start=1):
        lines.append(
            f"{idx}. <b>{item['subject']}</b> - до <code>{item['date']}</code>\n"
            f"   📌 {item['title']}"
        )
    lines.append("\nНажми на задачу ниже, чтобы отметить её выполненной, или добавь новую.")
    return "\n".join(lines)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user_name = message.from_user.first_name if message.from_user else "студент"
    text = (
        f"Привет, <b>{user_name}</b>! 👋\n\n"
        f"Я - <b>IT-навигатор первокурсника</b> для студентов 1-го курса <b>{COLLEGE_NAME}</b>.\n\n"
        "Здесь собрано всё, что нужно для учёбы в одном месте:\n"
        "• 🔄 Автоматическая проверка замен из ВК колледжа с проверкой актуальной даты\n"
        "• ⏰ Личный трекер дедлайнов, зачётов и сессии\n"
        "• 🔗 Полезные ссылки Морского колледжа и Moodle\n"
        "• 📞 Контакты и адрес колледжа на ул. Репина, 3\n"
        "• ❓ Ответы на частые вопросы и расписание звонков\n\n"
        "Жми нужную кнопку внизу."
    )
    await message.answer(text, reply_markup=main_menu_kb())


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Помощь")
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = (
        "ℹ️ <b>Справка по боту «IT-навигатор первокурсника»</b>\n\n"
        "<b>Доступные команды:</b>\n"
        "/start - главное меню\n"
        "/zameny - проверить свежие замены из ВК (с проверкой даты)\n"
        "/deadlines - список зачётов и добавление дедлайнов\n"
        "/links - полезные ссылки Морского колледжа\n"
        "/contacts - контакты и адрес Морского колледжа\n"
        "/faq - частые вопросы первокурсников и звонки\n"
        "/help - эта справка\n\n"
        "🎓 <i>Индивидуальный проект студентов гр. Пр/к-26-1:\n"
        "Луцюк Иван Алексеевич, Языджиев Темур Вейсельевич.\n"
        "Морской колледж СевГУ, Севастополь, 2026.</i>"
    )
    await message.answer(text, reply_markup=main_menu_kb())


@router.message(Command("zameny"))
@router.message(Command("schedule"))
@router.message(F.text == "🔄 Замены")
async def cmd_zameny(message: Message, state: FSMContext) -> None:
    await state.clear()
    status_msg = await message.answer("🔍 Проверяю свежие замены в официальной группе ВК (<b>vk.com/sev_mk</b>)...")

    try:
        post = await get_latest_schedule_post(force_refresh=True)
        if not post or not post.photos:
            await status_msg.edit_text("Не удалось найти свежий пост с фото замен в группе ВК Морского колледжа.")
            return

        ocr_text = await ocr_image_url(post.photos[0])
        target_date = extract_date_from_ocr(ocr_text)
        today = date.today()
        tomorrow = today + timedelta(days=1)

        if target_date is None:
            caption = (
                f"📸 <b>Свежий пост с заменами из ВК Морского колледжа</b>\n"
                f"🗓 Опубликовано: <code>{post.date_str}</code>\n"
                f"🔗 <a href=\"{post.url}\">Открыть пост в ВК</a>"
            )
            media = [
                InputMediaPhoto(media=u, caption=caption if idx == 0 else None)
                for idx, u in enumerate(post.photos[:4])
            ]
            await status_msg.delete()
            await message.answer_media_group(media=media)
            return

        fmt_target = target_date.strftime("%d.%m.%Y")
        fmt_today = today.strftime("%d.%m.%Y")

        if target_date < today:
            await status_msg.edit_text(
                f"✅ <b>На сегодня ({fmt_today}) и на завтра замен пока нет.</b>\n\n"
                f"Последний пост с изменениями в группе ВК был на <code>{fmt_target}</code> "
                f"(опубликован {post.date_str}).\n"
                f"🔗 <a href=\"{post.url}\">Посмотреть последний пост в ВК</a>",
                disable_web_page_preview=True,
            )
            return

        if target_date == today:
            header = f"⚠️ <b>Есть замены на сегодня ({fmt_target})!</b>"
        elif target_date == tomorrow:
            header = f"⚠️ <b>Есть замены на завтра ({fmt_target})!</b>"
        else:
            header = f"⚠️ <b>Есть замены на {fmt_target}!</b>"

        caption = (
            f"{header}\n"
            f"🗓 Опубликовано в ВК: <code>{post.date_str}</code>\n"
            f"🔗 <a href=\"{post.url}\">Открыть пост в ВК</a>"
        )
        media = [
            InputMediaPhoto(media=u, caption=caption if idx == 0 else None)
            for idx, u in enumerate(post.photos[:4])
        ]
        await status_msg.delete()
        await message.answer_media_group(media=media)
    except Exception as exc:
        await status_msg.edit_text(f"Не удалось проверить замены из ВК: {exc}")


@router.message(Command("links"))
@router.message(F.text == "🔗 Полезные ссылки")
async def cmd_links(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = (
        "🔗 <b>Полезные ресурсы Морского колледжа СевГУ</b>\n\n"
        "Все основные площадки, которые понадобятся на 1-м курсе - жми на нужную кнопку:"
    )
    await message.answer(text, reply_markup=links_kb())


@router.message(Command("contacts"))
@router.message(F.text == "📞 Контакты")
async def cmd_contacts(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(CONTACTS_TEXT, disable_web_page_preview=True)


@router.message(Command("faq"))
@router.message(F.text == "❓ FAQ первокурсника")
async def cmd_faq(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = (
        "❓ <b>Частые вопросы первокурсников (FAQ)</b>\n\n"
        "Выбери интересующий вопрос ниже:"
    )
    await message.answer(text, reply_markup=faq_kb())


@router.callback_query(F.data.startswith("faq:"))
async def cb_faq(callback: CallbackQuery) -> None:
    key = callback.data.split(":", 1)[1] if callback.data else ""
    item = FAQ_ITEMS.get(key)
    if item and callback.message:
        _, answer = item
        await callback.message.edit_text(answer, reply_markup=faq_kb())
    await callback.answer()


@router.message(Command("deadlines"))
@router.message(F.text == "⏰ Дедлайны")
async def cmd_deadlines(message: Message, state: FSMContext) -> None:
    await state.clear()
    user_id = message.from_user.id if message.from_user else 0
    items = get_deadlines(user_id)
    await message.answer(format_deadlines(items), reply_markup=deadlines_kb(items))


@router.callback_query(F.data == "dl:add")
async def cb_deadline_add(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(DeadlineForm.subject)
    if callback.message:
        await callback.message.answer(
            "➕ <b>Добавление дедлайна</b>\n\n"
            "Шаг 1 из 3. Напиши название предмета (например: <i>Информатика</i>).\n"
            "Для отмены отправь /cancel."
        )
    await callback.answer()


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Ок, действие отменено.", reply_markup=main_menu_kb())


@router.message(DeadlineForm.subject)
async def form_subject(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Напиши название предмета текстом.")
        return
    await state.update_data(subject=message.text.strip())
    await state.set_state(DeadlineForm.title)
    await message.answer("Шаг 2 из 3. Что именно нужно сдать? (например: <i>Зачёт по информатике</i>)")


@router.message(DeadlineForm.title)
async def form_title(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Напиши описание задачи текстом.")
        return
    await state.update_data(title=message.text.strip())
    await state.set_state(DeadlineForm.date)
    await message.answer("Шаг 3 из 3. Укажи дату сдачи (например: <i>25.12.2026</i>)")


@router.message(DeadlineForm.date)
async def form_date(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Укажи дату текстом, например: 25.12.2026")
        return
    data = await state.get_data()
    user_id = message.from_user.id if message.from_user else 0
    add_deadline(
        user_id=user_id,
        subject=data["subject"],
        title=data["title"],
        date_str=message.text.strip(),
    )
    await state.clear()
    items = get_deadlines(user_id)
    await message.answer(
        "✅ Дедлайн добавлен!\n\n" + format_deadlines(items),
        reply_markup=deadlines_kb(items),
    )


@router.callback_query(F.data.startswith("dl:del:"))
async def cb_deadline_del(callback: CallbackQuery) -> None:
    dl_id = callback.data.split(":", 2)[2] if callback.data else ""
    user_id = callback.from_user.id if callback.from_user else 0
    removed = remove_deadline(user_id, dl_id)
    items = get_deadlines(user_id)
    if callback.message:
        await callback.message.edit_text(format_deadlines(items), reply_markup=deadlines_kb(items))
    await callback.answer("Отмечено выполненным! ✅" if removed else "Уже удалено.")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    token = load_token()
    if not token:
        print(
            "ОШИБКА: не найден BOT_TOKEN!\n"
            "Создай файл .env рядом с bot.py и впиши туда:\n"
            "BOT_TOKEN=твой_токен_от_BotFather"
        )
        sys.exit(1)

    session = AiohttpSession()
    session._connector_init["family"] = 2
    bot = Bot(token=token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)
    print("Бот «IT-навигатор первокурсника» запущен! Нажми Ctrl+C для остановки.")
    while True:
        try:
            await dp.start_polling(bot)
            break
        except TelegramNetworkError as exc:
            logging.warning("Сбой сети Telegram (%s), повтор через 3 сек...", exc)
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
