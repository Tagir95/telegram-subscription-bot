from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message

from bot.config import CHANNEL_ID
from bot.db.engine import async_session_maker
from bot.db import repository as repo
from bot.filters import IsAdmin
from bot.utils.logger import logger

router = Router()
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


def _admin_display(user) -> str:
    return f"@{user.username}" if user.username else f"ID:{user.id}"


@router.callback_query(F.data.startswith("confirm_payment:"))
async def confirm_payment(callback: CallbackQuery, bot: Bot) -> None:
    payment_id = int(callback.data.split(":")[1])
    admin = callback.from_user

    async with async_session_maker() as session:
        payment = await repo.confirm_payment(session, payment_id, admin.id)

    if payment is None:
        await callback.answer("⚠️ Платёж не найден.", show_alert=True)
        return

    user_id = payment.user_id
    is_renewal = payment.is_renewal
    logger.info(f"[ADMIN] confirm payment_id={payment_id} admin_id={admin.id} user_id={user_id} renewal={is_renewal}")

    async with async_session_maker() as session:
        sub = await repo.get_active_subscription(session, user_id)

    end_date_str = sub.end_date.strftime("%d.%m.%Y") if sub else "—"

    invite_link = None
    if not is_renewal:
        try:
            link_obj = await bot.create_chat_invite_link(
                CHANNEL_ID,
                member_limit=1,
                name=f"payment_{payment_id}",
            )
            invite_link = link_obj.invite_link
        except Exception as e:
            logger.error(f"[ADMIN] Failed to create invite link: {e}")
            try:
                await bot.send_message(
                    admin.id,
                    f"⚠️ Не удалось создать ссылку для пользователя {user_id}.\n"
                    f"Ошибка: {e}\n\n"
                    f"Убедитесь, что бот является администратором канала с правом создания ссылок.",
                )
            except Exception:
                pass

    if is_renewal:
        user_text = (
            f"🎉 <b>Подписка успешно продлена!</b>\n\n"
            f"📅 Доступ открыт до <b>{end_date_str}</b>\n\n"
            f"Вы остаётесь в канале — ничего дополнительно делать не нужно."
        )
    elif invite_link:
        user_text = (
            f"🎉 <b>Ваша подписка активирована!</b>\n\n"
            f"📅 Доступ открыт до <b>{end_date_str}</b>\n\n"
            f"🔗 Ссылка для входа в закрытый канал:\n{invite_link}\n\n"
            f"⚠️ Ссылка одноразовая — не передавайте её другим людям."
        )
    else:
        user_text = (
            f"🎉 <b>Ваша подписка активирована!</b>\n\n"
            f"📅 Доступ открыт до <b>{end_date_str}</b>\n\n"
            f"⚠️ Автоматическая ссылка не создана. "
            f"Администратор добавит вас вручную в ближайшее время."
        )

    try:
        await bot.send_message(user_id, user_text, parse_mode="HTML")
    except Exception as e:
        logger.error(f"[ADMIN] Failed to notify user {user_id}: {e}")
        try:
            await bot.send_message(
                admin.id,
                f"⚠️ Не удалось отправить уведомление пользователю {user_id}.\n"
                f"Возможно, пользователь заблокировал бота.\nОшибка: {e}"
            )
        except Exception:
            pass

    renewal_mark = " (продление)" if is_renewal else ""
    admin_note = f"✅ Подтверждено{renewal_mark} администратором {_admin_display(admin)}"
    try:
        original_caption = callback.message.caption or ""
        await callback.message.edit_caption(
            caption=f"{original_caption}\n\n{admin_note}",
            parse_mode="HTML",
            reply_markup=None,
        )
    except Exception:
        try:
            await callback.message.edit_text(
                text=f"{callback.message.text or ''}\n\n{admin_note}",
                parse_mode="HTML",
                reply_markup=None,
            )
        except Exception as e:
            logger.warning(f"[ADMIN] Could not edit message: {e}")

    await callback.answer("✅ Платёж подтверждён, пользователь уведомлён.", show_alert=True)


@router.callback_query(F.data.startswith("reject_payment:"))
async def reject_payment(callback: CallbackQuery, bot: Bot) -> None:
    payment_id = int(callback.data.split(":")[1])
    admin = callback.from_user

    async with async_session_maker() as session:
        payment = await repo.reject_payment(session, payment_id, admin.id)

    if payment is None:
        await callback.answer("⚠️ Платёж не найден.", show_alert=True)
        return

    user_id = payment.user_id
    logger.info(f"[ADMIN] reject payment_id={payment_id} admin_id={admin.id} user_id={user_id}")

    try:
        await bot.send_message(
            user_id,
            "❌ <b>Ваш платёж не подтверждён.</b>\n\n"
            "Возможные причины:\n"
            "• Скриншот не читаем или не соответствует сумме\n"
            "• Платёж не поступил\n\n"
            "Если вы считаете, что произошла ошибка — свяжитесь с поддержкой.",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"[ADMIN] Failed to notify user {user_id} about rejection: {e}")
        try:
            await bot.send_message(
                admin.id,
                f"⚠️ Не удалось отправить уведомление пользователю {user_id}.\nОшибка: {e}"
            )
        except Exception:
            pass

    admin_note = f"❌ Отклонено администратором {_admin_display(admin)}"
    try:
        original_caption = callback.message.caption or ""
        await callback.message.edit_caption(
            caption=f"{original_caption}\n\n{admin_note}",
            parse_mode="HTML",
            reply_markup=None,
        )
    except Exception:
        try:
            await callback.message.edit_text(
                text=f"{callback.message.text or ''}\n\n{admin_note}",
                parse_mode="HTML",
                reply_markup=None,
            )
        except Exception as e:
            logger.warning(f"[ADMIN] Could not edit message: {e}")

    await callback.answer("❌ Платёж отклонён, пользователь уведомлён.", show_alert=True)
