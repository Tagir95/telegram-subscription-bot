from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def main_menu_kb(has_active_sub: bool = False) -> InlineKeyboardMarkup:
    if has_active_sub:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Продлить подписку", callback_data="renew_subscription")],
            [InlineKeyboardButton(text="ℹ️ Моя подписка", callback_data="my_subscription")],
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Купить подписку", callback_data="buy_subscription")]
    ])


def payment_info_kb(is_renewal: bool = False) -> InlineKeyboardMarkup:
    paid_cb = "i_paid_renewal" if is_renewal else "i_paid"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📎 Я оплатил(а)", callback_data=paid_cb)],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu")]
    ])


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_payment")]
    ])


def admin_payment_kb(payment_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"confirm_payment:{payment_id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_payment:{payment_id}"),
        ]
    ])
