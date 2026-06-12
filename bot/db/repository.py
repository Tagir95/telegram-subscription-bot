from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from bot.db.models import User, Payment, Subscription, PaymentStatus, SubscriptionStatus
from bot.config import SUBSCRIPTION_DAYS


async def get_or_create_user(session: AsyncSession, telegram_id: int, username: str | None,
                              first_name: str | None, last_name: str | None) -> User:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(
            telegram_id=telegram_id,
            username=username,
            first_name=first_name,
            last_name=last_name,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    else:
        user.username = username
        user.first_name = first_name
        user.last_name = last_name
        await session.commit()
    return user


async def create_payment(session: AsyncSession, user_id: int,
                          screenshot_path: str | None = None,
                          is_renewal: bool = False) -> Payment:
    payment = Payment(
        user_id=user_id,
        screenshot_path=screenshot_path,
        status=PaymentStatus.pending,
        is_renewal=is_renewal,
    )
    session.add(payment)
    await session.commit()
    await session.refresh(payment)
    return payment


async def get_payment(session: AsyncSession, payment_id: int) -> Payment | None:
    result = await session.execute(select(Payment).where(Payment.id == payment_id))
    return result.scalar_one_or_none()


async def confirm_payment(session: AsyncSession, payment_id: int, admin_id: int) -> Payment | None:
    payment = await get_payment(session, payment_id)
    if payment is None:
        return None
    payment.status = PaymentStatus.confirmed
    payment.admin_id = admin_id
    payment.updated_at = datetime.utcnow()

    if payment.is_renewal:
        # Extend existing active subscription or create fresh one from now
        existing = await get_active_subscription(session, payment.user_id)
        if existing:
            existing.end_date = existing.end_date + timedelta(days=SUBSCRIPTION_DAYS)
            existing.reminder_3d_sent = False
            existing.reminder_1d_sent = False
            existing.expired_notice_sent = False
            await session.commit()
            await session.refresh(payment)
            return payment
        else:
            # Last subscription may be expired — find it to extend from end_date if recent
            last = await get_last_subscription(session, payment.user_id)
            if last and (datetime.utcnow() - last.end_date).days <= 30:
                new_start = datetime.utcnow()
                new_end = last.end_date + timedelta(days=SUBSCRIPTION_DAYS)
                if new_end < new_start:
                    new_end = new_start + timedelta(days=SUBSCRIPTION_DAYS)
            else:
                new_start = datetime.utcnow()
                new_end = new_start + timedelta(days=SUBSCRIPTION_DAYS)
    else:
        new_start = datetime.utcnow()
        new_end = new_start + timedelta(days=SUBSCRIPTION_DAYS)

    subscription = Subscription(
        user_id=payment.user_id,
        start_date=new_start,
        end_date=new_end,
        status=SubscriptionStatus.active,
        payment_id=payment_id,
    )
    session.add(subscription)
    await session.commit()
    await session.refresh(payment)
    return payment


async def reject_payment(session: AsyncSession, payment_id: int, admin_id: int) -> Payment | None:
    payment = await get_payment(session, payment_id)
    if payment is None:
        return None
    payment.status = PaymentStatus.rejected
    payment.admin_id = admin_id
    payment.updated_at = datetime.utcnow()
    await session.commit()
    await session.refresh(payment)
    return payment


async def get_active_subscription(session: AsyncSession, user_id: int) -> Subscription | None:
    result = await session.execute(
        select(Subscription).where(
            Subscription.user_id == user_id,
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > datetime.utcnow()
        )
    )
    return result.scalar_one_or_none()


async def get_last_subscription(session: AsyncSession, user_id: int) -> Subscription | None:
    result = await session.execute(
        select(Subscription)
        .where(Subscription.user_id == user_id)
        .order_by(Subscription.end_date.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def has_pending_payment(session: AsyncSession, user_id: int) -> bool:
    result = await session.execute(
        select(Payment).where(
            Payment.user_id == user_id,
            Payment.status == PaymentStatus.pending
        )
    )
    return result.scalar_one_or_none() is not None


async def save_admin_message_id(session: AsyncSession, payment_id: int, message_id: int) -> None:
    await session.execute(
        update(Payment).where(Payment.id == payment_id).values(admin_message_id=message_id)
    )
    await session.commit()


# ── Scheduler helpers (Stage 2) ────────────────────────────────────────────

async def get_subscriptions_needing_reminder(session: AsyncSession, days: int) -> list[Subscription]:
    """Return active subscriptions whose end_date is within `days` days."""
    now = datetime.utcnow()
    window_end = now + timedelta(days=days)
    window_start = now + timedelta(days=days - 1)

    flag_col = Subscription.reminder_3d_sent if days == 3 else Subscription.reminder_1d_sent

    result = await session.execute(
        select(Subscription).where(
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > now,
            Subscription.end_date <= window_end,
            Subscription.end_date > window_start,
            flag_col == False,  # noqa: E712
        )
    )
    return list(result.scalars().all())


async def get_expired_active_subscriptions(session: AsyncSession) -> list[Subscription]:
    """Return subscriptions that have expired but are still marked active."""
    result = await session.execute(
        select(Subscription).where(
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date <= datetime.utcnow(),
            Subscription.expired_notice_sent == False,  # noqa: E712
        )
    )
    return list(result.scalars().all())


async def mark_reminder_sent(session: AsyncSession, sub_id: int, days: int) -> None:
    if days == 3:
        await session.execute(
            update(Subscription).where(Subscription.id == sub_id).values(reminder_3d_sent=True)
        )
    else:
        await session.execute(
            update(Subscription).where(Subscription.id == sub_id).values(reminder_1d_sent=True)
        )
    await session.commit()


async def expire_subscription(session: AsyncSession, sub_id: int) -> None:
    await session.execute(
        update(Subscription).where(Subscription.id == sub_id).values(
            status=SubscriptionStatus.expired,
            expired_notice_sent=True,
        )
    )
    await session.commit()
