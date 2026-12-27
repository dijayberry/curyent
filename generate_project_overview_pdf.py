from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "pdfs" / "CURYENT_Project_Overview.pdf"
LOGO = ROOT / "logo.png"

PAGE_W = 1240
PAGE_H = 1754
MARGIN = 88

INK = (31, 43, 61)
MUTED = (94, 108, 126)
BLUE = (41, 98, 167)
TEAL = (27, 139, 137)
GOLD = (224, 161, 52)
RED = (177, 69, 69)
PAPER = (248, 250, 253)
WHITE = (255, 255, 255)
PALE_BLUE = (232, 241, 250)
PALE_TEAL = (229, 244, 241)
PALE_GOLD = (250, 243, 224)
PALE_RED = (250, 236, 234)
RULE = (220, 227, 235)


def get_font(size, bold=False):
    font_name = "arialbd.ttf" if bold else "arial.ttf"
    font_path = Path("C:/Windows/Fonts") / font_name
    if font_path.exists():
        return ImageFont.truetype(str(font_path), size)
    return ImageFont.load_default()


FONT_BODY = get_font(25)
FONT_SMALL = get_font(20)
FONT_TINY = get_font(17)
FONT_BOLD = get_font(25, True)
FONT_H2 = get_font(38, True)
FONT_H1 = get_font(64, True)


def new_page():
    return Image.new("RGB", (PAGE_W, PAGE_H), PAPER)


def text_width(draw, text, font):
    return draw.textbbox((0, 0), text, font=font)[2]


def wrap_text(draw, text, font, max_width):
    result = []
    for paragraph in text.split("\n"):
        if not paragraph:
            result.append("")
            continue
        words = paragraph.split()
        line = ""
        for word in words:
            candidate = word if not line else line + " " + word
            if text_width(draw, candidate, font) <= max_width:
                line = candidate
            else:
                if line:
                    result.append(line)
                line = word
        if line:
            result.append(line)
    return result


def draw_paragraph(draw, x, y, text, font=FONT_BODY, fill=INK, max_width=PAGE_W - 2 * MARGIN, line_gap=7):
    lines = wrap_text(draw, text, font, max_width)
    line_height = font.getbbox("Ag")[3] - font.getbbox("Ag")[1] + line_gap
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height
    return y


def draw_bullet(draw, x, y, text, max_width, color=TEAL, font=FONT_BODY):
    draw.ellipse((x, y + 10, x + 12, y + 22), fill=color)
    return draw_paragraph(draw, x + 26, y, text, font, INK, max_width - 26) + 10


def draw_section_title(draw, y, title, eyebrow=None):
    if eyebrow:
        draw.text((MARGIN, y), eyebrow.upper(), font=FONT_TINY, fill=TEAL)
        y += 30
    draw.text((MARGIN, y), title, font=FONT_H2, fill=INK)
    y += 58
    draw.line((MARGIN, y, PAGE_W - MARGIN, y), fill=RULE, width=2)
    return y + 28


def draw_footer(draw, page_no):
    draw.line((MARGIN, PAGE_H - 82, PAGE_W - MARGIN, PAGE_H - 82), fill=RULE, width=2)
    draw.text((MARGIN, PAGE_H - 61), "CURYENT  |  Project overview  |  Source review only", font=FONT_TINY, fill=MUTED)
    page_label = str(page_no)
    draw.text((PAGE_W - MARGIN - text_width(draw, page_label, FONT_TINY), PAGE_H - 61), page_label, font=FONT_TINY, fill=MUTED)


def draw_card(draw, box, title, body, accent=BLUE, bg=WHITE, title_font=FONT_BOLD, body_font=FONT_SMALL):
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(box, radius=18, fill=bg, outline=RULE, width=2)
    draw.rounded_rectangle((x1, y1, x1 + 10, y2), radius=5, fill=accent)
    draw.text((x1 + 28, y1 + 22), title, font=title_font, fill=INK)
    draw_paragraph(draw, x1 + 28, y1 + 62, body, body_font, MUTED, x2 - x1 - 56, 6)


def draw_table(draw, x, y, widths, headers, rows, font=FONT_SMALL, row_padding=18):
    header_h = 56
    total_w = sum(widths)
    first_col_font = get_font(getattr(font, "size", 20), True)
    cell_fonts = [first_col_font] + [font] * (len(widths) - 1)
    draw.rounded_rectangle((x, y, x + total_w, y + header_h), radius=12, fill=INK)
    cursor_x = x
    for idx, header in enumerate(headers):
        draw.text((cursor_x + 14, y + 15), header, font=FONT_TINY, fill=WHITE)
        cursor_x += widths[idx]
    y += header_h
    line_height = max(cell_font.getbbox("Ag")[3] - cell_font.getbbox("Ag")[1] for cell_font in cell_fonts) + 6
    for row_index, row in enumerate(rows):
        wrapped = [wrap_text(draw, str(value), cell_fonts[col], widths[col] - 28) for col, value in enumerate(row)]
        row_h = max(1, max(len(lines) for lines in wrapped)) * line_height + row_padding * 2
        fill = WHITE if row_index % 2 == 0 else (242, 246, 250)
        draw.rectangle((x, y, x + total_w, y + row_h), fill=fill, outline=RULE, width=1)
        cursor_x = x
        for col, lines in enumerate(wrapped):
            line_y = y + row_padding
            cell_font = cell_fonts[col]
            for line in lines:
                draw.text((cursor_x + 14, line_y), line, font=cell_font, fill=INK if col == 0 else MUTED)
                line_y += line_height
            cursor_x += widths[col]
        y += row_h
    return y


def draw_arrow(draw, start, end, color=TEAL, width=5):
    draw.line((start, end), fill=color, width=width)
    x1, y1 = start
    x2, y2 = end
    if abs(x2 - x1) >= abs(y2 - y1):
        direction = 1 if x2 >= x1 else -1
        points = [(x2, y2), (x2 - 15 * direction, y2 - 10), (x2 - 15 * direction, y2 + 10)]
    else:
        direction = 1 if y2 >= y1 else -1
        points = [(x2, y2), (x2 - 10, y2 - 15 * direction), (x2 + 10, y2 - 15 * direction)]
    draw.polygon(points, fill=color)


def page_cover():
    page = new_page()
    draw = ImageDraw.Draw(page)
    draw.rectangle((0, 0, PAGE_W, 28), fill=TEAL)
    if LOGO.exists():
        logo = Image.open(LOGO).convert("RGBA")
        logo.thumbnail((190, 130))
        page.paste(logo, (PAGE_W - MARGIN - logo.width, 72), logo)
    draw.text((MARGIN, 98), "PRODUCT & TECHNICAL BRIEF", font=FONT_TINY, fill=TEAL)
    draw.text((MARGIN, 148), "CURYENT", font=FONT_H1, fill=INK)
    draw.text((MARGIN, 238), "Project overview", font=get_font(43), fill=BLUE)
    draw_paragraph(
        draw,
        MARGIN,
        316,
        "A source-based guide to the marketplace, user journeys, booking and payment flows, application structure, data stores, and implementation caveats.",
        get_font(28),
        MUTED,
        790,
        12,
    )
    draw.rounded_rectangle((MARGIN, 470, PAGE_W - MARGIN, 578), radius=18, fill=PALE_BLUE)
    draw.text((MARGIN + 28, 492), "In one sentence", font=FONT_BOLD, fill=BLUE)
    draw_paragraph(
        draw,
        MARGIN + 28,
        531,
        "CURYENT is a Flask-based marketplace intended to connect event clients with service providers in Kenya.",
        FONT_BODY,
        INK,
        PAGE_W - 2 * MARGIN - 56,
    )

    facts_y = 625
    facts = [("5", "provider categories"), ("7", "SQLite files referenced"), ("4", "main user roles"), ("2", "payment directions")]
    gap = 18
    card_w = (PAGE_W - 2 * MARGIN - gap * 3) // 4
    for idx, (number, label) in enumerate(facts):
        x = MARGIN + idx * (card_w + gap)
        draw.rounded_rectangle((x, facts_y, x + card_w, facts_y + 122), radius=16, fill=WHITE, outline=RULE, width=2)
        draw.text((x + 20, facts_y + 13), number, font=get_font(42, True), fill=TEAL if idx % 2 == 0 else BLUE)
        draw_paragraph(draw, x + 20, facts_y + 67, label, FONT_TINY, MUTED, card_w - 38, 4)

    y = draw_section_title(draw, 795, "At a glance", "Figure 1")
    left = (MARGIN, y + 20, MARGIN + 250, y + 190)
    middle = (MARGIN + 360, y + 20, MARGIN + 700, y + 190)
    right = (MARGIN + 810, y + 20, PAGE_W - MARGIN, y + 190)
    draw_card(draw, left, "People", "Clients • providers • administrators", accent=GOLD, bg=PALE_GOLD)
    draw_card(draw, middle, "Flask application", "Accounts • listings • bookings • chat • profiles • social • notifications", accent=BLUE, bg=PALE_BLUE)
    draw_card(draw, right, "SQLite data", "Separate feature databases with some replicated user data", accent=TEAL, bg=PALE_TEAL)
    draw_arrow(draw, (left[2] + 18, y + 105), (middle[0] - 18, y + 105))
    draw_arrow(draw, (middle[2] + 18, y + 105), (right[0] - 18, y + 105))
    ext_y = y + 252
    draw.rounded_rectangle((MARGIN + 175, ext_y, PAGE_W - MARGIN - 175, ext_y + 84), radius=16, fill=WHITE, outline=RULE, width=2)
    draw.text((MARGIN + 205, ext_y + 24), "External services", font=FONT_BOLD, fill=INK)
    draw.text((MARGIN + 430, ext_y + 24), "Africa’s Talking SMS  •  M-Pesa STK Push / B2C", font=FONT_SMALL, fill=MUTED)
    draw_arrow(draw, (MARGIN + 530, y + 192), (MARGIN + 530, ext_y - 10), color=BLUE)

    draw.text((MARGIN, 1320), "Prepared from the repository source and README", font=FONT_BOLD, fill=INK)
    draw.text((MARGIN, 1363), "4 December 2026  |  Implementation behavior was not runtime-tested for this report", font=FONT_SMALL, fill=MUTED)
    draw_paragraph(draw, MARGIN, 1432, "The codebase describes a broad service marketplace, but a few advertised controls and workflows are UI-only or depend on database state and environment configuration. Those distinctions are called out in this report.", FONT_SMALL, MUTED, PAGE_W - 2 * MARGIN)
    draw_footer(draw, 1)
    return page


def page_people_and_features():
    page = new_page()
    draw = ImageDraw.Draw(page)
    y = draw_section_title(draw, 82, "What the product offers", "01  /  Users and features")
    rows = [
        ("Clients", "Register, browse/search providers, view details, request bookings with event information, message providers, track booking updates, and leave feedback."),
        ("Providers", "Register in a service category, complete a role-specific profile and pricing, receive booking requests, accept or decline, chat, and receive payout after service approval."),
        ("All users", "Manage profile details and images, publish photo posts, view booking/feedback statistics, follow other users, and browse follower or mutual-connection pages."),
        ("Administrators", "Use an admin dashboard to inspect/manage users and bookings, browse selected database tables, customize interface labels/colors, and invoke database reset operations."),
    ]
    y = draw_table(draw, MARGIN, y, [190, PAGE_W - 2 * MARGIN - 190], ["WHO", "CAPABILITIES IN THE CODEBASE"], rows, FONT_SMALL, 20)
    y += 42
    y = draw_section_title(draw, y, "Provider categories", "Marketplace inventory")
    categories = [
        ("DJ", "Music and entertainment"),
        ("Venue", "Event locations"),
        ("Photographer", "Event photography"),
        ("Tent rental", "Event shelter and setup"),
        ("Caterer", "Food and catering"),
    ]
    gap = 16
    card_w = (PAGE_W - 2 * MARGIN - gap * 2) // 3
    for idx, (title, body) in enumerate(categories):
        row = idx // 3
        col = idx % 3
        x = MARGIN + col * (card_w + gap)
        card_y = y + row * 112
        draw_card(draw, (x, card_y, x + card_w, card_y + 94), title, body, accent=[BLUE, TEAL, GOLD, TEAL, BLUE][idx], bg=WHITE, title_font=FONT_BOLD, body_font=FONT_TINY)
    y += 250
    y = draw_section_title(draw, y, "Supporting user-facing features", "Beyond booking")
    items = [
        ("Accounts", "Registration, login, password reset and OTP flows; standard user passwords are hashed. Kenyan phone numbers are normalized to +254 format."),
        ("Profiles & social", "Role/user profiles, image uploads, photo posts, feedback and ratings, follow relationships, and social/review pages."),
        ("Messaging & alerts", "Text-based conversations and per-user notifications with read/unread state."),
        ("Installable web app", "A basic PWA manifest and service worker cache selected static files rather than the entire application."),
    ]
    card_gap = 18
    half_w = (PAGE_W - 2 * MARGIN - card_gap) // 2
    for idx, (title, body) in enumerate(items):
        col = idx % 2
        row = idx // 2
        x = MARGIN + col * (half_w + card_gap)
        cy = y + row * 160
        draw_card(draw, (x, cy, x + half_w, cy + 150), title, body, accent=TEAL if idx % 2 else BLUE, bg=WHITE)
    draw_footer(draw, 2)
    return page


def page_booking_and_money():
    page = new_page()
    draw = ImageDraw.Draw(page)
    y = draw_section_title(draw, 82, "How a booking moves", "02  /  Booking and money")
    steps = [
        ("1", "Request", "Client chooses a provider and submits event date/details."),
        ("2", "Decision", "Provider accepts or declines the request."),
        ("3", "Payment", "Client payment is initiated; status depends on the configured payment flow."),
        ("4", "Service", "Event is delivered and client/provider confirmations update the booking."),
        ("5", "Payout", "Provider payout is initiated after service approval, subject to configuration."),
    ]
    box_w = PAGE_W - 2 * MARGIN
    step_h = 118
    for idx, (number, title, body) in enumerate(steps):
        sy = y + idx * 139
        draw.rounded_rectangle((MARGIN, sy, MARGIN + box_w, sy + step_h), radius=16, fill=WHITE, outline=RULE, width=2)
        draw.ellipse((MARGIN + 22, sy + 25, MARGIN + 84, sy + 87), fill=TEAL if idx < 3 else BLUE)
        n_width = text_width(draw, number, FONT_BOLD)
        draw.text((MARGIN + 53 - n_width / 2, sy + 39), number, font=FONT_BOLD, fill=WHITE)
        draw.text((MARGIN + 110, sy + 21), title, font=FONT_BOLD, fill=INK)
        draw_paragraph(draw, MARGIN + 110, sy + 61, body, FONT_SMALL, MUTED, box_w - 145, 5)
        if idx < len(steps) - 1:
            draw_arrow(draw, (PAGE_W // 2, sy + step_h + 5), (PAGE_W // 2, sy + 132), color=TEAL, width=4)
    y += len(steps) * 139 + 20
    y = draw_section_title(draw, y, "Price and payment behavior", "Implementation details")
    draw.rounded_rectangle((MARGIN, y, PAGE_W - MARGIN, y + 235), radius=18, fill=PALE_GOLD, outline=(238, 221, 175), width=2)
    draw.text((MARGIN + 28, y + 22), "Booking price model in the source", font=FONT_BOLD, fill=INK)
    draw.text((MARGIN + 34, y + 75), "Base total = 1.8 × provider rate", font=get_font(30, True), fill=BLUE)
    draw.text((MARGIN + 34, y + 122), "Platform charge recorded = 0.8 × provider rate", font=FONT_BODY, fill=INK)
    draw_paragraph(draw, MARGIN + 620, y + 77, "The implementation also includes provider/loyalty and multi-provider discounts. Confirm the business rules and displayed totals against the live configuration before using this as a financial specification.", FONT_SMALL, MUTED, 390, 5)
    y += 263
    draw_card(draw, (MARGIN, y, PAGE_W - MARGIN, y + 170), "Integrations and fallbacks", "Africa’s Talking is used for SMS/OTP when credentials are set. M-Pesa integration includes customer STK Push and provider B2C payout calls. When M-Pesa is not configured, initiation can be reported as simulated; treat that path as a development fallback, not proof of a real payment.", accent=TEAL, bg=WHITE)
    draw_footer(draw, 3)
    return page


def page_architecture_and_data():
    page = new_page()
    draw = ImageDraw.Draw(page)
    y = draw_section_title(draw, 82, "How the application is assembled", "03  /  Architecture and data")
    draw_card(draw, (MARGIN, y, PAGE_W - MARGIN, y + 190), "Web application", "Python + Flask serves Jinja-rendered pages and feature APIs. `curyent.py` creates the app, registers feature blueprints, renders the home page, provides provider search/listing APIs, initializes databases, and injects a page-loader asset into most HTML responses.", accent=BLUE, bg=PALE_BLUE)
    y += 220
    draw_card(draw, (MARGIN, y, PAGE_W - MARGIN, y + 140), "Presentation layer", "HTML templates live under `templates/`; browser styling and behavior are in `static/css/` and `static/js/`. The service worker provides limited static-asset caching.", accent=TEAL, bg=PALE_TEAL)
    y += 170
    y = draw_section_title(draw, y, "SQLite files referenced", "Data footprint")
    db_rows = [
        ("curyent.db", "Core account and application data; role-specific provider data is also written here during signup."),
        ("booking.db", "Booking records and lifecycle state."),
        ("probase.db", "Provider/profile tables used by some booking and home-listing queries."),
        ("chatbase.db", "Conversations and text messages."),
        ("notibase.db", "User notifications and read/unread state."),
        ("admin.db", "Administrative data/settings."),
        ("social.db", "Follow relationships and social/review data."),
    ]
    y = draw_table(draw, MARGIN, y, [250, PAGE_W - 2 * MARGIN - 250], ["DATABASE", "ROLE INDICATED BY SOURCE"], db_rows, FONT_TINY, 11)
    y += 26
    draw_paragraph(draw, MARGIN, y, "User information is copied into multiple databases so feature modules can query it separately. The README describes six databases, while source code also references social.db.", FONT_TINY, MUTED, PAGE_W - 2 * MARGIN, 5)
    y += 63
    draw_card(draw, (MARGIN, y, PAGE_W - MARGIN, y + 150), "Deployment entry points", "`wsgi.py` is the PythonAnywhere entry point. The payout worker starts when `curyent.py` is run directly, but importing the app through `wsgi.py` does not start that worker. The PDF report generators are optional documentation tools and are not needed to run the application.", accent=GOLD, bg=WHITE, body_font=FONT_TINY)
    draw_footer(draw, 4)
    return page


def page_caveats():
    page = new_page()
    draw = ImageDraw.Draw(page)
    y = draw_section_title(draw, 82, "Important caveats before relying on it", "04  /  What the source review found")
    rows = [
        ("Provider data split", "Signup writes role-specific provider data to curyent.db, while some booking and home-listing queries expect tables in probase.db. Normal initialization does not appear to create/synchronize all of those tables there; listings/bookability can depend on existing database state."),
        ("Chat controls", "Text messages are stored and polled. Attachment controls do not implement file transfer, and call controls simulate a local connection rather than providing a real call service."),
        ("Payout scheduling", "The scheduler parses event_end_date without combining the separate end_time, so the actual payout trigger may not match the stated timing. It also starts only in direct-run mode, not via the WSGI import path."),
        ("Admin/database scope", "The admin database browser/reset list does not include social.db, despite the code referencing that database."),
        ("Production secrets", "The source assigns a fixed Flask session secret and contains a fixed admin password verifier; the README-described SECRET_KEY setting is not currently used for that assignment. OTP delivery failure can expose the OTP in a response or logs."),
        ("Documentation/runtime", "The README’s run command says `python curuent.py`; the actual file is `curyent.py`. The README lists a deployed site, but this report did not access or test it."),
    ]
    y = draw_table(draw, MARGIN, y, [230, PAGE_W - 2 * MARGIN - 230], ["AREA", "OBSERVATION / IMPACT"], rows, FONT_TINY, 14)
    y += 35
    y = draw_section_title(draw, y, "Practical next checks", "If preparing for production")
    checks = [
        "Reconcile provider profile schema and data writes/reads across curyent.db and probase.db; test fresh-install and populated-database paths.",
        "Move session/admin secrets to protected environment configuration, remove OTP values from error responses/logs, and rotate any credentials that may have been used.",
        "Verify payment and payout behavior with sandbox credentials, and align event-end scheduling with the intended end date/time and WSGI deployment model.",
        "Label or implement the chat attachment/call controls and clarify how social.db is backed up, browsed, and reset.",
    ]
    for item in checks:
        y = draw_bullet(draw, MARGIN + 4, y, item, PAGE_W - 2 * MARGIN - 8, color=GOLD, font=FONT_SMALL) + 8
    y += 12
    draw.rounded_rectangle((MARGIN, y, PAGE_W - MARGIN, y + 122), radius=16, fill=PALE_BLUE)
    draw.text((MARGIN + 24, y + 18), "Scope note", font=FONT_BOLD, fill=BLUE)
    draw_paragraph(draw, MARGIN + 24, y + 57, "This overview summarizes the reviewed README and source files. It is not a security audit, deployment verification, or end-to-end test report; behavior may differ with database contents and environment variables.", FONT_SMALL, INK, PAGE_W - 2 * MARGIN - 48, 5)
    draw_footer(draw, 5)
    return page


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    pages = [
        page_cover(),
        page_people_and_features(),
        page_booking_and_money(),
        page_architecture_and_data(),
        page_caveats(),
    ]
    pages[0].save(
        OUTPUT,
        "PDF",
        resolution=150.0,
        save_all=True,
        append_images=pages[1:],
        title="CURYENT Project Overview",
        author="CURYENT source review",
        subject="Features, architecture, workflows, databases, and implementation caveats",
        creator="generate_project_overview_pdf.py",
    )
    print(f"Created {OUTPUT} ({len(pages)} pages)")


if __name__ == "__main__":
    main()