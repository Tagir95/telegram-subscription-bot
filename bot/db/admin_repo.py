from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, desc
from bot.db.models import User, Payment, Subscription, PaymentStatus, SubscriptionStatus

PAGE_SIZE = 10


async def get_stats(session: AsyncSession) -> dict:
    now = datetime.utcnow()
    cutoff = now + timedelta(days=3)

    total_users = (await session.execute(select(func.count()).select_from(User))).scalar() or 0
    active_subs = (await session.execute(
        select(func.count()).select_from(Subscription).where(
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > now,
        )
    )).scalar() or 0
    pending_payments = (await session.execute(
        select(func.count()).select_from(Payment).where(Payment.status == PaymentStatus.pending)
    )).scalar() or 0
    expiring_3d = (await session.execute(
        select(func.count()).select_from(Subscription).where(
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > now,
            Subscription.end_date <= cutoff,
        )
    )).scalar() or 0

    return {
        "total_users": total_users,
        "active_subs": active_subs,
        "pending_payments": pending_payments,
        "expiring_3d": expiring_3d,
    }


async def get_users_paginated(session: AsyncSession, page: int):
    now = datetime.utcnow()
    offset = page * PAGE_SIZE

    total = (await session.execute(select(func.count()).select_from(User))).scalar() or 0

    stmt = (
        select(User, Subscription)
        .outerjoin(
            Subscription,
            and_(
                Subscription.user_id == User.telegram_id,
                Subscription.status == SubscriptionStatus.active,
                Subscription.end_date > now,
            ),
        )
        .order_by(desc(User.registered_at))
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    result = await session.execute(stmt)
    return result.all(), total


async def get_active_subs_paginated(session: AsyncSession, page: int):
    now = datetime.utcnow()
    offset = page * PAGE_SIZE

    total = (await session.execute(
        select(func.count()).select_from(Subscription).where(
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > now,
        )
    )).scalar() or 0

    stmt = (
        select(Subscription, User)
        .join(User, User.telegram_id == Subscription.user_id)
        .where(
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > now,
        )
        .order_by(Subscription.end_date.asc())
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    result = await session.execute(stmt)
    return result.all(), total


async def get_expiring_subs(session: AsyncSession, days: int = 3):
    now = datetime.utcnow()
    cutoff = now + timedelta(days=days)

    stmt = (
        select(Subscription, User)
        .join(User, User.telegram_id == Subscription.user_id)
        .where(
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > now,
            Subscription.end_date <= cutoff,
        )
        .order_by(Subscription.end_date.asc())
    )
    result = await session.execute(stmt)
    return result.all()


async def get_payments_paginated(session: AsyncSession, page: int):
    offset = page * PAGE_SIZE
    total = (await session.execute(select(func.count()).select_from(Payment))).scalar() or 0

    stmt = (
        select(Payment, User)
        .join(User, User.telegram_id == Payment.user_id)
        .order_by(desc(Payment.created_at))
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    result = await session.execute(stmt)
    return result.all(), total


async def search_users(session: AsyncSession, query: str):
    now = datetime.utcnow()

    try:
        uid = int(query)
        where_clause = User.telegram_id == uid
    except ValueError:
        uname = query.lstrip("@").lower()
        where_clause = func.lower(User.username).contains(uname)

    stmt = (
        select(User, Subscription)
        .outerjoin(
            Subscription,
            and_(
                Subscription.user_id == User.telegram_id,
                Subscription.status == SubscriptionStatus.active,
                Subscription.end_date > now,
            ),
        )
        .where(where_clause)
        .limit(20)
    )
    result = await session.execute(stmt)
    return result.all()


async def get_user_full_info(session: AsyncSession, user_id: int):
    user = await session.get(User, user_id)
    if not user:
        return None, [], []

    subs = list((await session.execute(
        select(Subscription).where(Subscription.user_id == user_id).order_by(desc(Subscription.id)).limit(5)
    )).scalars())

    pays = list((await session.execute(
        select(Payment).where(Payment.user_id == user_id).order_by(desc(Payment.id)).limit(5)
    )).scalars())

    return user, subs, pays


async def get_payment_by_id(session: AsyncSession, payment_id: int):
    return (await session.execute(select(Payment).where(Payment.id == payment_id))).scalar_one_or_none()


async def admin_extend_subscription(session: AsyncSession, user_id: int, days: int):
    now = datetime.utcnow()
    result = await session.execute(
        select(Subscription).where(
            Subscription.user_id == user_id,
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > now,
        )
    )
    sub = result.scalar_one_or_none()

    if sub:
        sub.end_date = sub.end_date + timedelta(days=days)
        sub.reminder_3d_sent = False
        sub.reminder_1d_sent = False
    else:
        sub = Subscription(
            user_id=user_id,
            start_date=now,
            end_date=now + timedelta(days=days),
            status=SubscriptionStatus.active,
        )
        session.add(sub)

    await session.commit()
    await session.refresh(sub)
    return sub


async def admin_deactivate_subscription(session: AsyncSession, user_id: int) -> bool:
    now = datetime.utcnow()
    result = await session.execute(
        select(Subscription).where(
            Subscription.user_id == user_id,
            Subscription.status == SubscriptionStatus.active,
            Subscription.end_date > now,
        )
    )
    sub = result.scalar_one_or_none()
    if not sub:
        return False
    sub.status = SubscriptionStatus.expired
    sub.expired_notice_sent = True
    await session.commit()
    return True


async def get_all_for_export(session: AsyncSession):
    now = datetime.utcnow()
    stmt = (
        select(User, Subscription)
        .outerjoin(
            Subscription,
            and_(
                Subscription.user_id == User.telegram_id,
                Subscription.status == SubscriptionStatus.active,
                Subscription.end_date > now,
            ),
        )
        .order_by(desc(User.registered_at))
    )
    result = await session.execute(stmt)
    return result.all()
