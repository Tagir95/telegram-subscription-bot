import io
import os
from datetime import datetime

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    BufferedInputFile,
)

from bot.config import CHANNEL_ID, SUBSCRIPTION_DAYS
from bot.db.engine import async_session_maker
from bot.db import admin_repo
from bot.filters import IsAdmin
from bot.utils.logger import logger

router = Router()
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

PAGE_SIZE = 10


# ── FSM ────────────────────────────────────────────────────────────────────────

class AdminPanelStates(StatesGroup):
    search = State()
    add_user = State()
    add_days = State()


# ── Keyboard helpers ───────────────────────────────────────────────────────────

def _main_kb(stats: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📋 Все пользователи", callback_data="adm_u:0"),
            InlineKeyboardButton(text="✅ Активные подписки", callback_data="adm_s:0"),
        ],
        [
            InlineKeyboardButton(text=f"⏳ Истекают за 3 дня ({stats['expiring_3d']})", callback_data="adm_e"),
            InlineKeyboardButton(text="📊 История оплат", callback_data="adm_p:0"),
        ],
        [
            InlineKeyboardButton(text="🔍 Поиск пользователя", callback_data="adm_search"),
            InlineKeyboardButton(text="📤 Выгрузить Excel", callback_data="adm_export"),
        ],
        [
            InlineKeyboardButton(text="🛠 Ручное управление", callback_data="adm_add"),
        ],
    ])


def _back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 В меню", callback_data="adm_main")]
    ])


def _paginate_kb(page: int, total: int, prefix: str, item_rows: list = None) -> InlineKeyboardMarkup:
    buttons = list(item_rows or [])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Пред.", callback_data=f"{prefix}:{page - 1}"))
    if (page + 1) * PAGE_SIZE < total:
        nav.append(InlineKeyboardButton(text="▶️ След.", callback_data=f"{prefix}:{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton(text="🔙 В меню", callback_data="adm_main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _user_detail_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔄 Продлить +30 дней", callback_data=f"adm_ext:{user_id}"),
            InlineKeyboardButton(text="⛔ Деактивировать", callback_data=f"adm_dct:{user_id}"),
        ],
        [InlineKeyboardButton(text="🔙 К списку", callback_data="adm_u:0")],
    ])


def _confirm_extend_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Продлить", callback_data=f"adm_extok:{user_id}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"adm_ud:{user_id}"),
        ]
    ])


def _confirm_deact_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Деактивировать", callback_data=f"adm_dctok:{user_id}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"adm_ud:{user_id}"),
        ]
    ])


# ── Formatting helpers ─────────────────────────────────────────────────────────

def _fmt_user(user) -> str:
    name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "—"
    uname = f" (@{user.username})" if user.username else ""
    return f"{name}{uname}"


def _short_name(user) -> str:
    return (user.first_name or user.username or str(user.telegram_id))[:16]


def _fmt_sub(sub) -> str:
    if sub and sub.end_date > datetime.utcnow():
        return f"✅ до {sub.end_date.strftime('%d.%m.%y')}"
    return "❌ нет подписки"


def _status_icon(status_val: str) -> str:
    return {"confirmed": "✅", "rejected": "❌", "pending": "⏳"}.get(status_val, "❓")


async def _safe_edit(callback: CallbackQuery, text: str, kb: InlineKeyboardMarkup) -> None:
    try:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")


# ── /admin ─────────────────────────────────────────────────────────────────────

@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        stats = await admin_repo.get_stats(session)
    text = _stats_text(stats)
    await message.answer(text, reply_markup=_main_kb(stats), parse_mode="HTML")


@router.callback_query(F.data == "adm_main")
async def cb_admin_main(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        stats = await admin_repo.get_stats(session)
    await _safe_edit(callback, _stats_text(stats), _main_kb(stats))
    await callback.answer()


def _stats_text(stats: dict) -> str:
    return (
        f"🛠 <b>Панель администратора</b>\n\n"
        f"👥 Пользователей: <b>{stats['total_users']}</b>\n"
        f"✅ Активных подписок: <b>{stats['active_subs']}</b>\n"
        f"⏳ Истекают за 3 дня: <b>{stats['expiring_3d']}</b>\n"
        f"💳 Ожидают подтверждения: <b>{stats['pending_payments']}</b>"
    )


# ── Все пользователи ───────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm_u:"))
async def cb_users_list(callback: CallbackQuery) -> None:
    page = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        rows, total = await admin_repo.get_users_paginated(session, page)

    if not rows:
        await _safe_edit(callback, "Пользователи не найдены.", _back_kb())
        await callback.answer()
        return

    pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    lines = [f"📋 <b>Все пользователи</b> (стр. {page + 1}/{pages}, всего: {total})\n"]
    btns = []
    for i, (user, sub) in enumerate(rows, page * PAGE_SIZE + 1):
        lines.append(f"{i}. {_fmt_user(user)} — {_fmt_sub(sub)}")
        btns.append(InlineKeyboardButton(text=f"👤 {_short_name(user)}", callback_data=f"adm_ud:{user.telegram_id}"))

    item_rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    await _safe_edit(callback, "\n".join(lines), _paginate_kb(page, total, "adm_u", item_rows))
    await callback.answer()


# ── Активные подписки ──────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm_s:"))
async def cb_active_subs(callback: CallbackQuery) -> None:
    page = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        rows, total = await admin_repo.get_active_subs_paginated(session, page)

    if not rows:
        await _safe_edit(callback, "✅ Активных подписок нет.", _back_kb())
        await callback.answer()
        return

    pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    lines = [f"✅ <b>Активные подписки</b> (стр. {page + 1}/{pages}, всего: {total})\n"]
    btns = []
    for i, (sub, user) in enumerate(rows, page * PAGE_SIZE + 1):
        lines.append(f"{i}. {_fmt_user(user)} — до {sub.end_date.strftime('%d.%m.%Y')}")
        btns.append(InlineKeyboardButton(text=f"👤 {_short_name(user)}", callback_data=f"adm_ud:{user.telegram_id}"))

    item_rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    await _safe_edit(callback, "\n".join(lines), _paginate_kb(page, total, "adm_s", item_rows))
    await callback.answer()


# ── Истекают за 3 дня ─────────────────────────────────────────────────────────

@router.callback_query(F.data == "adm_e")
async def cb_expiring(callback: CallbackQuery) -> None:
    async with async_session_maker() as session:
        rows = await admin_repo.get_expiring_subs(session, days=3)

    if not rows:
        await _safe_edit(callback, "⏳ Подписок, истекающих в ближайшие 3 дня, нет.", _back_kb())
        await callback.answer()
        return

    lines = [f"⏳ <b>Истекают в ближайшие 3 дня</b> ({len(rows)} шт.)\n"]
    btns = []
    for i, (sub, user) in enumerate(rows, 1):
        lines.append(f"{i}. {_fmt_user(user)} — {sub.end_date.strftime('%d.%m.%Y')}")
        btns.append(InlineKeyboardButton(text=f"👤 {_short_name(user)}", callback_data=f"adm_ud:{user.telegram_id}"))

    item_rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    item_rows.append([InlineKeyboardButton(text="🔙 В меню", callback_data="adm_main")])
    await _safe_edit(callback, "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=item_rows))
    await callback.answer()


# ── История оплат ──────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm_p:"))
async def cb_payments(callback: CallbackQuery) -> None:
    page = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        rows, total = await admin_repo.get_payments_paginated(session, page)

    if not rows:
        await _safe_edit(callback, "📊 История оплат пуста.", _back_kb())
        await callback.answer()
        return

    pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    lines = [f"📊 <b>История оплат</b> (стр. {page + 1}/{pages}, всего: {total})\n"]
    btns = []
    for i, (pay, user) in enumerate(rows, page * PAGE_SIZE + 1):
        icon = _status_icon(pay.status.value)
        renew = " 🔄" if pay.is_renewal else ""
        lines.append(f"{i}. #{pay.id} {_fmt_user(user)} — {icon}{renew} {pay.created_at.strftime('%d.%m.%y')}")
        btns.append(InlineKeyboardButton(text=f"#{pay.id}", callback_data=f"adm_pay:{pay.id}"))

    item_rows = [btns[i:i + 5] for i in range(0, len(btns), 5)]
    await _safe_edit(callback, "\n".join(lines), _paginate_kb(page, total, "adm_p", item_rows))
    await callback.answer()


@router.callback_query(F.data.startswith("adm_pay:"))
async def cb_payment_detail(callback: CallbackQuery, bot: Bot) -> None:
    payment_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        pay = await admin_repo.get_payment_by_id(session, payment_id)

    if not pay:
        await callback.answer("Платёж не найден.", show_alert=True)
        return

    STATUS_TEXT = {"confirmed": "✅ Подтверждён", "rejected": "❌ Отклонён", "pending": "⏳ Ожидает"}
    renewal = " (продление)" if pay.is_renewal else ""
    popup = (
        f"💳 Платёж #{pay.id}{renewal}\n"
        f"User ID: {pay.user_id}\n"
        f"Статус: {STATUS_TEXT.get(pay.status.value, '?')}\n"
        f"Дата: {pay.created_at.strftime('%d.%m.%Y %H:%M')}"
    )
    await callback.answer(popup[:200], show_alert=True)

    if pay.screenshot_path and os.path.exists(pay.screenshot_path):
        try:
            with open(pay.screenshot_path, "rb") as f:
                data = f.read()
            ext = pay.screenshot_path.rsplit(".", 1)[-1].lower()
            buf_file = BufferedInputFile(data, filename=f"payment_{payment_id}.{ext}")
            caption = f"📸 Скриншот платежа #{payment_id} | User: {pay.user_id}"
            if ext in ("jpg", "jpeg", "png", "webp"):
                await bot.send_photo(callback.from_user.id, photo=buf_file, caption=caption)
            else:
                await bot.send_document(callback.from_user.id, document=buf_file, caption=caption)
        except Exception as e:
            logger.warning(f"[ADMIN PANEL] Could not resend screenshot for payment {payment_id}: {e}")


# ── Карточка пользователя ──────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm_ud:"))
async def cb_user_detail(callback: CallbackQuery) -> None:
    user_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        user, subs, pays = await admin_repo.get_user_full_info(session, user_id)

    if not user:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return

    now = datetime.utcnow()
    active_sub = next((s for s in subs if s.status.value == "active" and s.end_date > now), None)
    sub_text = (
        f"✅ Активна до <b>{active_sub.end_date.strftime('%d.%m.%Y')}</b>"
        if active_sub else "❌ Нет активной подписки"
    )

    pays_lines = []
    for p in pays[:5]:
        icon = _status_icon(p.status.value)
        pays_lines.append(f"  {icon} #{p.id} — {p.created_at.strftime('%d.%m.%y')}")
    pays_text = ("\n\n💳 Последние платежи:\n" + "\n".join(pays_lines)) if pays_lines else ""

    name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "—"
    text = (
        f"👤 <b>{name}</b>\n"
        f"📛 Username: {'@' + user.username if user.username else 'нет'}\n"
        f"🆔 ID: <code>{user.telegram_id}</code>\n"
        f"📅 Регистрация: {user.registered_at.strftime('%d.%m.%Y')}\n\n"
        f"📋 Подписка: {sub_text}"
        f"{pays_text}"
    )
    await _safe_edit(callback, text, _user_detail_kb(user_id))
    await callback.answer()


# ── Продление ─────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm_ext:"))
async def cb_extend_confirm(callback: CallbackQuery) -> None:
    user_id = int(callback.data.split(":")[1])
    await _safe_edit(
        callback,
        f"🔄 Продлить подписку пользователя <code>{user_id}</code> на <b>{SUBSCRIPTION_DAYS} дней</b>?\n\n"
        f"Если подписка активна — срок сдвинется от текущей даты.\n"
        f"Если истекла — создастся новая от сегодня.",
        _confirm_extend_kb(user_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm_extok:"))
async def cb_extend_ok(callback: CallbackQuery, bot: Bot) -> None:
    user_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        sub = await admin_repo.admin_extend_subscription(session, user_id, days=SUBSCRIPTION_DAYS)

    logger.info(f"[ADMIN PANEL] Extended sub for user_id={user_id} until {sub.end_date}")

    try:
        await bot.send_message(
            user_id,
            f"🎉 <b>Администратор продлил вашу подписку!</b>\n\n"
            f"📅 Подписка активна до <b>{sub.end_date.strftime('%d.%m.%Y')}</b>",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning(f"[ADMIN PANEL] Could not notify user {user_id}: {e}")

    await _safe_edit(
        callback,
        f"✅ Подписка продлена до <b>{sub.end_date.strftime('%d.%m.%Y')}</b>.",
        InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="← К пользователю", callback_data=f"adm_ud:{user_id}"),
            InlineKeyboardButton(text="В меню", callback_data="adm_main"),
        ]]),
    )
    await callback.answer("✅ Готово!")


# ── Деактивация ───────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("adm_dct:"))
async def cb_deact_confirm(callback: CallbackQuery) -> None:
    user_id = int(callback.data.split(":")[1])
    await _safe_edit(
        callback,
        f"⛔ Деактивировать подписку пользователя <code>{user_id}</code>?\n\n"
        f"Пользователь будет удалён из канала и получит уведомление.",
        _confirm_deact_kb(user_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm_dctok:"))
async def cb_deact_ok(callback: CallbackQuery, bot: Bot) -> None:
    user_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        ok = await admin_repo.admin_deactivate_subscription(session, user_id)

    if not ok:
        await callback.answer("У пользователя нет активной подписки.", show_alert=True)
        return

    logger.info(f"[ADMIN PANEL] Deactivated sub for user_id={user_id}")

    try:
        await bot.ban_chat_member(CHANNEL_ID, user_id)
        await bot.unban_chat_member(CHANNEL_ID, user_id)
    except Exception as e:
        logger.warning(f"[ADMIN PANEL] Could not remove {user_id} from channel: {e}")

    try:
        await bot.send_message(
            user_id,
            "⛔ <b>Ваша подписка была деактивирована администратором.</b>\n\n"
            "Если вы считаете это ошибкой — свяжитесь с поддержкой.",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning(f"[ADMIN PANEL] Could not notify user {user_id}: {e}")

    await _safe_edit(
        callback,
        f"✅ Подписка пользователя <code>{user_id}</code> деактивирована.",
        InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="← К пользователю", callback_data=f"adm_ud:{user_id}"),
            InlineKeyboardButton(text="В меню", callback_data="adm_main"),
        ]]),
    )
    await callback.answer("✅ Готово!")


# ── Поиск ──────────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "adm_search")
async def cb_search_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminPanelStates.search)
    await _safe_edit(
        callback,
        "🔍 <b>Поиск пользователя</b>\n\nВведите <b>@username</b> или <b>Telegram ID</b>:",
        _back_kb(),
    )
    await callback.answer()


@router.message(AdminPanelStates.search)
async def msg_search_query(message: Message, state: FSMContext) -> None:
    await state.clear()
    query = message.text.strip()

    async with async_session_maker() as session:
        rows = await admin_repo.search_users(session, query)

    if not rows:
        await message.answer(f"🔍 По запросу «{query}» ничего не найдено.", reply_markup=_back_kb())
        return

    lines = [f"🔍 <b>Результаты:</b> «{query}» ({len(rows)} шт.)\n"]
    btns = []
    for user, sub in rows:
        lines.append(f"• {_fmt_user(user)} — {_fmt_sub(sub)}")
        btns.append(InlineKeyboardButton(text=f"👤 {_short_name(user)}", callback_data=f"adm_ud:{user.telegram_id}"))

    item_rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    item_rows.append([InlineKeyboardButton(text="🔙 В меню", callback_data="adm_main")])
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=item_rows), parse_mode="HTML")


# ── Выгрузка Excel ────────────────────────────────────────────────────────────

@router.callback_query(F.data == "adm_export")
async def cb_export_excel(callback: CallbackQuery, bot: Bot) -> None:
    await callback.answer("⏳ Формирую файл...", show_alert=False)

    async with async_session_maker() as session:
        rows = await admin_repo.get_all_for_export(session)

    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Подписчики"

        headers = ["№", "Имя", "Username", "Telegram ID", "Регистрация", "Статус подписки", "Начало", "Окончание"]
        ws.append(headers)

        fill = PatternFill("solid", fgColor="4472C4")
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = fill
            cell.alignment = Alignment(horizontal="center")

        now = datetime.utcnow()
        for idx, (user, sub) in enumerate(rows, 1):
            name = f"{user.first_name or ''} {user.last_name or ''}".strip()
            has_sub = sub and sub.end_date > now
            ws.append([
                idx,
                name,
                f"@{user.username}" if user.username else "",
                user.telegram_id,
                user.registered_at.strftime("%d.%m.%Y"),
                "Активна" if has_sub else "Нет",
                sub.start_date.strftime("%d.%m.%Y") if sub else "",
                sub.end_date.strftime("%d.%m.%Y") if sub else "",
            ])

        for col in ws.columns:
            width = max((len(str(c.value or "")) for c in col), default=0)
            ws.column_dimensions[col[0].column_letter].width = min(width + 4, 40)

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        fname = f"subscribers_{datetime.utcnow().strftime('%Y%m%d_%H%M')}.xlsx"
        await bot.send_document(
            callback.from_user.id,
            document=BufferedInputFile(buf.read(), filename=fname),
            caption=f"📊 Список подписчиков — {len(rows)} пользователей",
        )
        logger.info(f"[ADMIN PANEL] Excel sent to {callback.from_user.id}")

    except Exception as e:
        logger.error(f"[ADMIN PANEL] Excel export failed: {e}")
        await bot.send_message(callback.from_user.id, f"⚠️ Ошибка при формировании файла: {e}")


# ── Ручное управление ─────────────────────────────────────────────────────────

@router.callback_query(F.data == "adm_add")
async def cb_add_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminPanelStates.add_user)
    await _safe_edit(
        callback,
        "🛠 <b>Ручное управление подпиской</b>\n\n"
        "Введите <b>Telegram ID</b> или <b>@username</b> пользователя,\n"
        "которому хотите добавить или продлить подписку:",
        _back_kb(),
    )
    await callback.answer()


@router.message(AdminPanelStates.add_user)
async def msg_add_user_input(message: Message, state: FSMContext) -> None:
    query = message.text.strip()

    async with async_session_maker() as session:
        rows = await admin_repo.search_users(session, query)

    if not rows:
        await message.answer(
            f"❌ Пользователь «{query}» не найден.\n\n"
            f"Пользователь должен хотя бы раз написать боту /start.",
            reply_markup=_back_kb(),
        )
        return

    if len(rows) > 1:
        lines = ["🔍 Найдено несколько пользователей — выберите:"]
        btns = []
        for user, sub in rows[:10]:
            lines.append(f"• {_fmt_user(user)} — {_fmt_sub(sub)}")
            btns.append(InlineKeyboardButton(text=f"👤 {_short_name(user)}", callback_data=f"adm_manu:{user.telegram_id}"))
        item_rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
        item_rows.append([InlineKeyboardButton(text="🔙 В меню", callback_data="adm_main")])
        await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=item_rows), parse_mode="HTML")
        await state.clear()
        return

    user, sub = rows[0]
    await state.update_data(target_user_id=user.telegram_id)
    await state.set_state(AdminPanelStates.add_days)

    await message.answer(
        f"👤 <b>{_fmt_user(user)}</b>\n"
        f"🆔 ID: <code>{user.telegram_id}</code>\n"
        f"📋 Статус: {_fmt_sub(sub)}\n\n"
        f"На сколько дней добавить/продлить подписку?\n"
        f"(введите число, например <b>30</b>)",
        parse_mode="HTML",
        reply_markup=_back_kb(),
    )


@router.callback_query(F.data.startswith("adm_manu:"))
async def cb_manual_user_selected(callback: CallbackQuery, state: FSMContext) -> None:
    user_id = int(callback.data.split(":")[1])
    await state.update_data(target_user_id=user_id)
    await state.set_state(AdminPanelStates.add_days)

    async with async_session_maker() as session:
        user, subs, _ = await admin_repo.get_user_full_info(session, user_id)

    now = datetime.utcnow()
    active_sub = next((s for s in subs if s.status.value == "active" and s.end_date > now), None)

    await _safe_edit(
        callback,
        f"👤 <b>{_fmt_user(user)}</b>\n"
        f"📋 Статус: {_fmt_sub(active_sub)}\n\n"
        f"На сколько дней добавить/продлить подписку?\n"
        f"(введите число, например <b>30</b>)",
        _back_kb(),
    )
    await callback.answer()


@router.message(AdminPanelStates.add_days)
async def msg_add_days_input(message: Message, state: FSMContext, bot: Bot) -> None:
    try:
        days = int(message.text.strip())
        if not 1 <= days <= 3650:
            raise ValueError
    except ValueError:
        await message.answer("⚠️ Введите корректное число дней от 1 до 3650.")
        return

    data = await state.get_data()
    user_id = data.get("target_user_id")
    await state.clear()

    if not user_id:
        await message.answer("⚠️ Пользователь не выбран. Начните заново.", reply_markup=_back_kb())
        return

    async with async_session_maker() as session:
        sub = await admin_repo.admin_extend_subscription(session, user_id, days=days)

    logger.info(f"[ADMIN PANEL] Manual sub set for user_id={user_id} days={days} until={sub.end_date}")

    try:
        await bot.send_message(
            user_id,
            f"🎉 <b>Администратор выдал/продлил вашу подписку!</b>\n\n"
            f"📅 Подписка активна до <b>{sub.end_date.strftime('%d.%m.%Y')}</b>",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning(f"[ADMIN PANEL] Could not notify user {user_id}: {e}")

    await message.answer(
        f"✅ Подписка для <code>{user_id}</code> установлена до <b>{sub.end_date.strftime('%d.%m.%Y')}</b>.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="← К пользователю", callback_data=f"adm_ud:{user_id}"),
            InlineKeyboardButton(text="В меню", callback_data="adm_main"),
        ]]),
        parse_mode="HTML",
    )
