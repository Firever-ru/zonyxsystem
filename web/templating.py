import markdown as md_lib
from fastapi.templating import Jinja2Templates

from app.config import settings

templates = Jinja2Templates(directory="web/templates")
templates.env.globals["bot_username"] = settings.telegram_bot_username
templates.env.globals["site_base_url"] = settings.site_base_url
templates.env.globals["price_first_device"] = settings.price_first_device
templates.env.globals["price_extra_device"] = settings.price_extra_device

templates.env.filters["markdown"] = lambda text: md_lib.markdown(text or "", extensions=["extra", "nl2br"])
