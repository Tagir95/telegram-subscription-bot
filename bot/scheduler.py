from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from aiogram import Bot

from bot.config import CHANNEL_ID, SUBSCRIPTION_DAYS
from bot.db.engine import async_session_maker
from bot.db import repository as repo
from bot.keyboards import main_menu_kb
from bot.utils.logger import logger


async def check_subscriptions(bot: Bot) -> None:
    logger.info("[SCHEDULER] Running subscription check...")

    async with async_session_maker() as session:
        # ── 3-day reminders ───────────────────────────────────────────────
        subs_3d = await repo.get_subscriptions_needing_reminder(session, days=3)
        for sub in subs_3d:
            try:
                await bot.send_message(
                    sub.user_id,
                    f"⏰ <b>Ваша подписка заканчивается через 3 дня</b>\n\n"
                    f"📅 Срок действия: до <b>{sub.end_date.strftime('%d.%m.%Y')}</b>\n\n"
                    f"Чтобы не потерять доступ к каналу, продлите подписку заранее.",
                    reply_markup=main_menu_kb(has_active_sub=True),
                    parse_mode="HTML",
                )
                await repo.mark_reminder_sent(session, sub.id, days=3)
                logger.info(f"[SCHEDULER] Sent 3d reminder to user_id={sub.user_id}")
            except Exception as e:
                logger.error(f"[SCHEDULER] Failed to send 3d reminder to {sub.user_id}: {e}")

        # ── 1-day reminders ───────────────────────────────────────────────
        subs_1d = await repo.get_subscriptions_needing_reminder(session, days=1)
        for sub in subs_1d:
            try:
                await bot.send_message(
                    sub.user_id,
                    f"🚨 <b>Ваша подписка заканчивается завтра!</b>\n\n"
                    f"📅 Срок действия: до <b>{sub.end_date.strftime('%d.%m.%Y')}</b>\n\n"
                    f"Продлите подписку сегодня, чтобы сохранить доступ без перерыва.",
                    reply_markup=main_menu_kb(has_active_sub=True),
                    parse_mode="HTML",
                )
                await repo.mark_reminder_sent(session, sub.id, days=1)
                logger.info(f"[SCHEDULER] Sent 1d reminder to user_id={sub.user_id}")
            except Exception as e:
                logger.error(f"[SCHEDULER] Failed to send 1d reminder to {sub.user_id}: {e}")

        # ── Expired subscriptions ─────────────────────────────────────────
        expired_subs = await repo.get_expired_active_subscriptions(session)
        for sub in expired_subs:
            # 1. Remove from channel
            try:
                await bot.ban_chat_member(CHANNEL_ID, sub.user_id)
                await bot.unban_chat_member(CHANNEL_ID, sub.user_id)
                logger.info(f"[SCHEDULER] Removed user_id={sub.user_id} from channel")
            except Exception as e:
                logger.warning(f"[SCHEDULER] Could not remove user_id={sub.user_id} from channel: {e}")

            # 2. Notify user
            try:
                await bot.send_message(
                    sub.user_id,
                    "😔 <b>Ваша подписка истекла.</b>\n\n"
                    "Ваш доступ к закрытому каналу завершён.\n\n"
                    "Чтобы снова получить доступ — оформите новую подписку.",
                    reply_markup=main_menu_kb(has_active_sub=False),
                    parse_mode="HTML",
                )
                logger.info(f"[SCHEDULER] Sent expiry notice to user_id={sub.user_id}")
            except Exception as e:
                logger.error(f"[SCHEDULER] Failed to notify user_id={sub.user_id} about expiry: {e}")

            # 3. Mark as expired in DB
            await repo.expire_subscription(session, sub.id)

    logger.info(f"[SCHEDULER] Check done. Reminders 3d: {len(subs_3d)}, 1d: {len(subs_1d)}, expired: {len(expired_subs)}")


def create_scheduler(bot: Bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        check_subscriptions,
        trigger=IntervalTrigger(hours=2),
        args=[bot],
        id="subscription_check",
        name="Check subscriptions",
        replace_existing=True,
    )
    return scheduler
