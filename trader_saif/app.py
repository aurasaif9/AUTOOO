import logging

from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from .config import settings
from .handlers import (callback_router, checker_command, future_command, live_command, start, stop_command,
                       text_router)
from .history import init_db
from .market_data import MarketDataClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)


async def post_init(application: Application):
    init_db()
    application.bot_data["market_client"] = MarketDataClient()


async def post_shutdown(application: Application):
    for session in application.bot_data.get("sessions", {}).values():
        if not session["task"].done():
            session["task"].cancel()
    client = application.bot_data.get("market_client")
    if client:
        await client.close()


async def on_error(update, context):
    log.error("Unhandled error", exc_info=context.error)


def build_application(token: str) -> Application:
    app = Application.builder().token(token).post_init(post_init).post_shutdown(post_shutdown).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("live", live_command))
    app.add_handler(CommandHandler("future", future_command))
    app.add_handler(CommandHandler("checker", checker_command))
    app.add_handler(CommandHandler("stop", stop_command))
    app.add_handler(CallbackQueryHandler(callback_router))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, text_router))
    app.add_error_handler(on_error)
    return app


def main():
    if not settings.token:
        raise SystemExit("BOT_TOKEN is missing. Copy .env.example to .env and add your Telegram bot token.")
    log.info("TRADER SAIF BOT is starting")
    build_application(settings.token).run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
