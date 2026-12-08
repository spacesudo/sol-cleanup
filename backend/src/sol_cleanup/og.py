from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from .models import WalletAutopsy

W, H = 1200, 630
BG, TEXT, MUTED, FAINT = "#09090b", "#ededef", "#8b8b93", "#5c5c64"
RED, GREEN, ACCENT = "#f87171", "#34d399", "#a78bfa"


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


def _money(v: float) -> str:
    return f"{'-' if v < 0 else '+'}${abs(v):,.2f}"


def render_card(a: WalletAutopsy) -> bytes:
    """1200x630 share image for a wallet autopsy."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    x = 72
    d.rounded_rectangle((x, 64, x + 36, 100), radius=10, fill=ACCENT)
    d.text((x + 52, 66), "Sol Cleanup  ·  Wallet Autopsy", font=_font(30), fill=MUTED)
    d.text((x, 136), f"{a.owner[:4]}…{a.owner[-4:]}", font=_font(30), fill=FAINT)

    s = a.summary
    total = s.realized_pnl_usd + s.unrealized_pnl_usd
    d.text((x, 180), _money(total), font=_font(104), fill=GREEN if total >= 0 else RED)
    d.text((x, 306), "total PnL", font=_font(28), fill=MUTED)
    headline = (
        f"{s.dead} dead token{'s' if s.dead != 1 else ''} cost {_money(-s.lost_to_dead_usd)[1:]}"
        if s.dead
        else f"{s.losers} losing tokens out of {s.tokens_traded}"
    )
    d.text((x, 360), headline, font=_font(44), fill=TEXT)

    y = 430
    for t in a.tokens[:3]:
        name = (t.symbol or t.name or t.mint[:6])[:14]
        d.text((x, y), name, font=_font(30), fill=TEXT)
        d.text((x + 300, y), _money(t.pnl_usd), font=_font(30), fill=RED)
        d.text((x + 560, y), t.cause.value.replace("_", " "), font=_font(30), fill=MUTED)
        y += 42
    d.text((x, H - 48), "sol-cleanup.vercel.app  ·  Data by CoinGecko", font=_font(24), fill=FAINT)

    buf = BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
