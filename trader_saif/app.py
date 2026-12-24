import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from .config import settings
from .handlers import (admin_command, callback_router, checker_command, future_command, live_command, myplan_command,
                       plans_command, start, stop_command, text_router)
from . import store
from .history import init_db
from .market_data import MarketDataClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)


async def post_init(application: Application):
    init_db()
    store.list_plans()  # creates the plan / user tables on first start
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
    app.add_handler(CommandHandler("plans", plans_command))
    app.add_handler(CommandHandler("myplan", myplan_command))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CallbackQueryHandler(callback_router))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, text_router))
    app.add_error_handler(on_error)
    return app


class _Health(BaseHTTPRequestHandler):
    """Tiny page so hosts that need an open port (Render Web Service) see the bot as live."""

    def _reply(self, body: bool):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        if body:
            self.wfile.write(b"TRADER SAIF BOT is running")

    def do_GET(self):
        self._reply(True)

    def do_HEAD(self):
        self._reply(False)

    def log_message(self, *args):
        pass


def start_health_server(port=None):
    """Open the port named by PORT (set by Render); does nothing when PORT is not set."""
    port = port if port is not None else os.getenv("PORT", "").strip()
    if port == "":
        return None
    server = ThreadingHTTPServer(("0.0.0.0", int(port)), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("Health page listening on port %s", server.server_address[1])
    return server


def main():
    if not settings.token:
        raise SystemExit("BOT_TOKEN is missing. Copy .env.example to .env and add your Telegram bot token.")
    log.info("TRADER SAIF BOT is starting")
    start_health_server()
    build_application(settings.token).run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
