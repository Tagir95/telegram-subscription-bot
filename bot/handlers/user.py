import os
import time
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from bot.config import (
    ADMIN_CHAT_ID, SUBSCRIPTION_PRICE,
    SUBSCRIPTION_CURRENCY, SUBSCRIPTION_DAYS, PAYMENT_DETAILS, SCREENSHOTS_DIR
)
from bot.db.engine import async_session_maker
from bot.db import repository as repo
from bot.keyboards import main_menu_kb, payment_info_kb, cancel_kb, admin_payment_kb
from bot.utils.logger import logger

router = Router()


class PaymentStates(StatesGroup):
    waiting_for_screenshot = State()
    waiting_for_renewal_screenshot = State()


def _user_display(user) -> str:
    parts = []
    if user.first_name:
        parts.append(user.first_name)
    if user.last_name:
        parts.append(user.last_name)
    name = " ".join(parts) or "—"
    username = f"@{user.username}" if user.username else "нет"
    return f"👤 {name} | {username} | ID: <code>{user.id}</code>"


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        await repo.get_or_create_user(
            session,
            telegram_id=message.from_user.id,
            username=message.from_user.username,
            first_name=message.from_user.first_name,
            last_name=message.from_user.last_name,
        )
        sub = await repo.get_active_subscription(session, message.from_user.id)

    logger.info(f"[START] user_id={message.from_user.id} username={message.from_user.username}")

    if sub:
        await message.answer(
            f"👋 <b>С возвращением!</b>\n\n"
            f"✅ Ваша подписка активна до <b>{sub.end_date.strftime('%d.%m.%Y')}</b>.",
            reply_markup=main_menu_kb(has_active_sub=True),
            parse_mode="HTML",
        )
    else:
        await message.answer(
            "👋 <b>Добро пожаловать!</b>\n\n"
            "Этот бот предоставляет доступ в закрытый клуб.\n"
            "Нажмите кнопку ниже, чтобы оформить подписку.",
            reply_markup=main_menu_kb(has_active_sub=False),
            parse_mode="HTML",
        )


@router.callback_query(F.data == "my_subscription")
async def my_subscription(callback: CallbackQuery) -> None:
    async with async_session_maker() as session:
        sub = await repo.get_active_subscription(session, callback.from_user.id)

    if sub:
        await callback.message.edit_text(
            f"📋 <b>Ваша подписка</b>\n\n"
            f"✅ Статус: <b>Активна</b>\n"
            f"📅 Действует до: <b>{sub.end_date.strftime('%d.%m.%Y')}</b>",
            reply_markup=main_menu_kb(has_active_sub=True),
            parse_mode="HTML",
        )
    else:
        await callback.message.edit_text(
            "❌ У вас нет активной подписки.",
            reply_markup=main_menu_kb(has_active_sub=False),
            parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data == "buy_subscription")
async def buy_subscription(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        sub = await repo.get_active_subscription(session, callback.from_user.id)
        if sub:
            await callback.message.edit_text(
                f"✅ У вас уже есть активная подписка до <b>{sub.end_date.strftime('%d.%m.%Y')}</b>.\n\n"
                f"Для продления используйте кнопку «🔄 Продлить подписку».",
                reply_markup=main_menu_kb(has_active_sub=True),
                parse_mode="HTML",
            )
            await callback.answer()
            return

        pending = await repo.has_pending_payment(session, callback.from_user.id)
        if pending:
            await callback.message.edit_text(
                "⏳ Ваш предыдущий платёж уже отправлен на проверку. Ожидайте подтверждения от администратора.",
                reply_markup=main_menu_kb(has_active_sub=False),
                parse_mode="HTML",
            )
            await callback.answer()
            return

    await _show_payment_info(callback, is_renewal=False)


@router.callback_query(F.data == "renew_subscription")
async def renew_subscription(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        pending = await repo.has_pending_payment(session, callback.from_user.id)
        if pending:
            await callback.message.edit_text(
                "⏳ Ваш предыдущий платёж уже отправлен на проверку. Ожидайте подтверждения от администратора.",
                reply_markup=main_menu_kb(has_active_sub=True),
                parse_mode="HTML",
            )
            await callback.answer()
            return
        sub = await repo.get_active_subscription(session, callback.from_user.id)

    extra = ""
    if sub:
        from datetime import timedelta
        new_end = sub.end_date + timedelta(days=SUBSCRIPTION_DAYS)
        extra = f"\n📅 После продления подписка будет действовать до <b>{new_end.strftime('%d.%m.%Y')}</b>"

    await _show_payment_info(callback, is_renewal=True, extra=extra)


async def _show_payment_info(callback: CallbackQuery, is_renewal: bool, extra: str = "") -> None:
    label = "🔄 <b>Продление подписки</b>" if is_renewal else "💳 <b>Подписка в закрытый клуб</b>"
    text = (
        f"{label}\n\n"
        f"📅 Срок: <b>{SUBSCRIPTION_DAYS} дней</b>\n"
        f"💰 Стоимость: <b>{SUBSCRIPTION_PRICE} {SUBSCRIPTION_CURRENCY}</b>"
        f"{extra}\n\n"
        f"<b>Как оплатить:</b>\n"
        f"1. Переведите {SUBSCRIPTION_PRICE} {SUBSCRIPTION_CURRENCY} по реквизитам:\n"
        f"   <code>{PAYMENT_DETAILS}</code>\n"
        f"2. В комментарии укажите ваш Telegram ID: <code>{callback.from_user.id}</code>\n"
        f"3. После оплаты нажмите кнопку «📎 Я оплатил(а)» и пришлите скриншот чека.\n\n"
        f"⚠️ Без скриншота доступ не выдаётся."
    )
    await callback.message.edit_text(text, reply_markup=payment_info_kb(is_renewal=is_renewal), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "i_paid")
async def i_paid(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PaymentStates.waiting_for_screenshot)
    await callback.message.edit_text(
        "📸 Пришлите скриншот или фото чека об оплате.\n\n"
        "Бот автоматически отправит его администратору на проверку.",
        reply_markup=cancel_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "i_paid_renewal")
async def i_paid_renewal(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PaymentStates.waiting_for_renewal_screenshot)
    await callback.message.edit_text(
        "📸 Пришлите скриншот или фото чека об оплате (продление).\n\n"
        "Бот автоматически отправит его администратору на проверку.",
        reply_markup=cancel_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "cancel_payment")
async def cancel_payment(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        sub = await repo.get_active_subscription(session, callback.from_user.id)
    await callback.message.edit_text(
        "❌ Отправка отменена. Вы можете вернуться в главное меню.",
        reply_markup=main_menu_kb(has_active_sub=sub is not None),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "back_to_menu")
async def back_to_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        sub = await repo.get_active_subscription(session, callback.from_user.id)
    await callback.message.edit_text(
        "👋 <b>Главное меню</b>",
        reply_markup=main_menu_kb(has_active_sub=sub is not None),
        parse_mode="HTML",
    )
    await callback.answer()


async def _handle_screenshot(message: Message, state: FSMContext, bot, is_renewal: bool = False) -> None:
    os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
    timestamp = int(time.time())
    user_id = message.from_user.id

    if message.photo:
        file = message.photo[-1]
        file_ext = "jpg"
        file_id = file.file_id
    elif message.document:
        file = message.document
        file_ext = file.file_name.rsplit(".", 1)[-1] if "." in (file.file_name or "") else "bin"
        file_id = file.file_id
    else:
        await message.answer(
            "⚠️ Пожалуйста, отправьте <b>фото</b> или <b>документ</b> (скриншот чека).",
            parse_mode="HTML",
        )
        return

    file_path = os.path.join(SCREENSHOTS_DIR, f"{user_id}_{timestamp}.{file_ext}")
    tg_file = await bot.get_file(file_id)
    await bot.download_file(tg_file.file_path, destination=file_path)

    async with async_session_maker() as session:
        payment = await repo.create_payment(
            session, user_id, screenshot_path=file_path, is_renewal=is_renewal
        )

    logger.info(f"[PAYMENT] payment_id={payment.id} user_id={user_id} is_renewal={is_renewal} file={file_path}")

    user_info = _user_display(message.from_user)
    renewal_mark = " 🔄 <b>ПРОДЛЕНИЕ</b>" if is_renewal else ""
    admin_caption = (
        f"💰 <b>Новая оплата ожидает подтверждения</b>{renewal_mark}\n\n"
        f"{user_info}\n"
        f"🆔 Payment ID: <code>{payment.id}</code>"
    )

    try:
        if message.photo:
            sent = await bot.send_photo(
                ADMIN_CHAT_ID,
                photo=file_id,
                caption=admin_caption,
                reply_markup=admin_payment_kb(payment.id),
                parse_mode="HTML",
            )
        else:
            sent = await bot.send_document(
                ADMIN_CHAT_ID,
                document=file_id,
                caption=admin_caption,
                reply_markup=admin_payment_kb(payment.id),
                parse_mode="HTML",
            )

        async with async_session_maker() as session:
            await repo.save_admin_message_id(session, payment.id, sent.message_id)

    except Exception as e:
        logger.error(f"[PAYMENT] Failed to notify admin: {e}")
        await message.answer(
            "⚠️ Не удалось уведомить администратора. Попробуйте позже или свяжитесь с поддержкой.",
        )
        return

    await state.clear()
    async with async_session_maker() as session:
        sub = await repo.get_active_subscription(session, user_id)
    await message.answer(
        "✅ Ваш платёж отправлен на проверку. Ожидайте подтверждения — обычно это занимает до 24 часов.",
        reply_markup=main_menu_kb(has_active_sub=sub is not None),
        parse_mode="HTML",
    )


@router.message(PaymentStates.waiting_for_screenshot, F.photo | F.document)
async def receive_screenshot(message: Message, state: FSMContext) -> None:
    bot = message.bot
    await _handle_screenshot(message, state, bot, is_renewal=False)


@router.message(PaymentStates.waiting_for_renewal_screenshot, F.photo | F.document)
async def receive_renewal_screenshot(message: Message, state: FSMContext) -> None:
    bot = message.bot
    await _handle_screenshot(message, state, bot, is_renewal=True)


@router.message(PaymentStates.waiting_for_screenshot)
async def wrong_file_type(message: Message) -> None:
    await message.answer(
        "⚠️ Пожалуйста, отправьте <b>фото</b> или <b>документ</b> (скриншот чека).",
        parse_mode="HTML",
    )


@router.message(PaymentStates.waiting_for_renewal_screenshot)
async def wrong_renewal_file_type(message: Message) -> None:
    await message.answer(
        "⚠️ Пожалуйста, отправьте <b>фото</b> или <b>документ</b> (скриншот чека).",
        parse_mode="HTML",
    )
