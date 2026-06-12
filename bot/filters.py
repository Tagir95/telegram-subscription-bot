from aiogram.filters import Filter
from aiogram.types import Message, CallbackQuery
from bot.config import ADMIN_IDS


class IsAdmin(Filter):
    async def __call__(self, event: Message | CallbackQuery) -> bool:
        user = event.from_user
        return user is not None and user.id in ADMIN_IDS
