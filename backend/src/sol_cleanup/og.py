from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from .models import CheckStatus, TokenXray, WalletAutopsy

W, H = 1200, 630
BG, TEXT, MUTED, FAINT = "#09090b", "#ededef", "#8b8b93", "#5c5c64"
RED, GREEN, ACCENT, AMBER = "#f87171", "#34d399", "#a78bfa", "#fbbf24"
LINE = "#1f1f24"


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


def score_color(score: int) -> str:
    return GREEN if score >= 80 else AMBER if score >= 50 else RED


def render_token_card(x: TokenXray) -> bytes:
    """1200x630 share image for a token X-ray: score ring, grade and the worst findings."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    x0 = 72
    d.rounded_rectangle((x0, 64, x0 + 36, 100), radius=10, fill=ACCENT)
    d.text((x0 + 52, 66), "Sol Cleanup  ·  Token X-ray", font=_font(30), fill=MUTED)

    color = score_color(x.score)
    cx, cy, r = 960, 300, 150
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=LINE, width=22)
    d.arc((cx - r, cy - r, cx + r, cy + r), start=-90, end=-90 + 360 * x.score / 100, fill=color, width=22)
    d.text((cx, cy - 12), str(x.score), font=_font(120), fill=TEXT, anchor="mm")
    d.text((cx, cy + 70), "/ 100", font=_font(30), fill=MUTED, anchor="mm")

    name = (x.symbol or x.name or x.mint[:6])[:16]
    d.text((x0, 150), name, font=_font(88), fill=TEXT)
    d.text((x0, 262), x.grade, font=_font(48), fill=color)
    y = 350
    bad = [c for c in sorted(x.checks, key=lambda c: c.penalty) if c.penalty][:4]
    for c in bad or []:
        dot = RED if c.status == CheckStatus.BAD else AMBER
        d.ellipse((x0, y + 12, x0 + 14, y + 26), fill=dot)
        d.text((x0 + 30, y), f"{c.label}: {c.value}"[:38], font=_font(32), fill=TEXT)
        y += 48
    if not bad:
        d.text((x0, y), "No major red flags found.", font=_font(32), fill=GREEN)
    d.text((x0, H - 48), "sol-cleanup.vercel.app  ·  Data by CoinGecko", font=_font(24), fill=FAINT)

    buf = BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
