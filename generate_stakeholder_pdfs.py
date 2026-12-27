import re
from pathlib import Path

from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdf_canvas

from generate_project_overview_pdf import (
    BLUE,
    FONT_BODY,
    FONT_BOLD,
    FONT_H1,
    FONT_H2,
    FONT_SMALL,
    FONT_TINY,
    GOLD,
    INK,
    LOGO,
    MARGIN,
    PAGE_H,
    PAGE_W,
    PALE_BLUE,
    PALE_GOLD,
    PALE_RED,
    PALE_TEAL,
    RED,
    RULE,
    TEAL,
    WHITE,
    draw_bullet,
    draw_card,
    draw_paragraph,
    draw_section_title,
    draw_table,
    get_font,
    new_page,
)


ROOT = Path(__file__).resolve().parent
PDF_OUTPUT_DIR = ROOT / "pdfs"
PREPARED_DATE = "4 December 2026"
PAGE_COUNT = 5
PDF_SCALE = 72 / 150


def draw_footer(draw, audience, page_no):
    draw.line((MARGIN, PAGE_H - 82, PAGE_W - MARGIN, PAGE_H - 82), fill=RULE, width=2)
    label = f"CURYENT  |  {audience}  |  Discussion draft  |  {page_no}/{PAGE_COUNT}"
    draw.text((MARGIN, PAGE_H - 61), label, font=FONT_TINY, fill=(94, 108, 126))


def start_page(eyebrow, title, audience, page_no):
    page = new_page()
    draw = ImageDraw.Draw(page)
    draw.rectangle((0, 0, PAGE_W, 24), fill=TEAL)
    draw.text((MARGIN, 65), eyebrow.upper(), font=FONT_TINY, fill=TEAL)
    draw.text((MARGIN, 101), title, font=FONT_H2, fill=INK)
    draw.line((MARGIN, 163, PAGE_W - MARGIN, 163), fill=RULE, width=2)
    draw_footer(draw, audience, page_no)
    return page, draw


def draw_brand(page, draw, label):
    if LOGO.exists():
        logo = Image.open(LOGO).convert("RGBA")
        logo.thumbnail((150, 100))
        page.paste(logo, (PAGE_W - MARGIN - logo.width, 62), logo)
    draw.text((MARGIN, 75), label.upper(), font=FONT_TINY, fill=TEAL)
    draw.text((MARGIN, 108), "CURYENT", font=FONT_H1, fill=INK)


LETTER_DETAILS = {
    "Sponsor partnership brief": {
        "application_subject": "Request to discuss sponsorship and a CURYENT pilot partnership",
        "approval_subject": "Decision on CURYENT sponsorship / partnership request",
        "request_label": "partnership / support request",
        "approval_caveat": "Any sponsorship or partnership is subject to written terms approved by [organization], including scope, amount, reporting, and conditions. This template does not create a funding commitment or partnership agreement.",
    },
    "Licensing technical brief": {
        "application_subject": "Request for guidance on the applicable license / permit application",
        "approval_subject": "Decision / response to CURYENT authorization inquiry",
        "request_label": "license / authorization request",
        "approval_caveat": "Any authorization is subject to applicable law and formal documents issued by [organization]. This template does not replace a required permit or certificate and is not evidence that the applicant is licensed.",
    },
    "Bank financing discussion brief": {
        "application_subject": "Request for consideration of business financing",
        "approval_subject": "Decision on CURYENT business financing request",
        "request_label": "financing request",
        "approval_caveat": "Any financing is subject to bank due diligence and final executed facility documents. This letter is not a binding offer or commitment to lend unless expressly stated in those documents.",
    },
}


def draw_dotted_line(draw, x, y, width):
    for dot_x in range(x, x + width, 10):
        draw.ellipse((dot_x, y, dot_x + 2, y + 2), fill=RULE)


def draw_fillin_paragraph(draw, x, y, parts, font=FONT_SMALL, fill=INK, max_width=PAGE_W - 2 * MARGIN):
    cursor_x = x
    line_height = font.getbbox("Ag")[3] - font.getbbox("Ag")[1] + 18
    text_height = font.getbbox("Ag")[3] - font.getbbox("Ag")[1]
    max_x = x + max_width

    def next_line():
        nonlocal cursor_x, y
        y += line_height
        cursor_x = x

    for part in parts:
        if isinstance(part, tuple):
            kind, value = part
            if kind == "field":
                if cursor_x > x and cursor_x + value > max_x:
                    next_line()
                draw_dotted_line(draw, int(cursor_x), int(y + text_height + 4), value)
                cursor_x += value
            elif kind == "choice":
                choice_width = 28 + draw.textlength(value, font=FONT_TINY) + 18
                if cursor_x > x and cursor_x + choice_width > max_x:
                    next_line()
                circle_y = y + max(0, (text_height - 18) // 2)
                draw.ellipse((cursor_x, circle_y, cursor_x + 18, circle_y + 18), outline=RULE, width=2)
                draw.text((cursor_x + 28, y), value, font=FONT_TINY, fill=fill)
                cursor_x += choice_width
        else:
            for token in re.findall(r"\s+|\S+", part):
                if token.isspace():
                    if cursor_x > x:
                        cursor_x += draw.textlength(token, font=font)
                    continue
                token_width = draw.textlength(token, font=font)
                if cursor_x > x and cursor_x + token_width > max_x:
                    next_line()
                draw.text((cursor_x, y), token, font=font, fill=fill)
                cursor_x += token_width

    return y + line_height


def correspondence_pages(audience):
    details = LETTER_DETAILS[audience]
    pages = []
    field = lambda width: ("field", width)

    page, draw = start_page("04 / Letter template", "Application letter", audience, 4)
    draw.rounded_rectangle((MARGIN, 190, PAGE_W - MARGIN, 270), radius=14, fill=PALE_GOLD, outline=(238, 221, 175), width=2)
    draw_paragraph(
        draw,
        MARGIN + 20,
        207,
        "Print and complete the dotted lines by hand. Verify all statements and attach supporting evidence; this is not an official application form.",
        FONT_TINY,
        INK,
        PAGE_W - 2 * MARGIN - 40,
        5,
    )

    y = 292
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Date: ", field(360)])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["To: ", field(500)])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["", field(760)])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["", field(760)])
    y += 12
    draw.text((MARGIN, y), "RE: " + details["application_subject"], font=FONT_BOLD, fill=BLUE)
    y += 48
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Dear ", field(360), ","])
    y += 10
    y = draw_fillin_paragraph(
        draw,
        MARGIN,
        y,
        [
            "I, ", field(220), ", am the ", field(180), " of ", field(300),
            " (registration number ", field(180), "). I respectfully submit this request for your consideration.",
        ],
    )
    y += 8

    if audience == "Sponsor partnership brief":
        request_parts = [
            "I request sponsorship or partnership support in the form of ", field(320),
            " for a CURYENT pilot in ", field(220), " lasting ", field(160),
            ". The pilot will support ", field(360), " and aims to achieve ", field(360),
            ". The proposed budget and reporting arrangements are ", field(330), ".",
        ]
    elif audience == "Licensing technical brief":
        request_parts = [
            "I request guidance on or consideration for the ", field(300),
            " required for CURYENT to ", field(340), ". Our proposed operating locations are ",
            field(260), ", and our role in the service or payment process is ", field(330),
            ". Our current authorization status and relevant supporting records are ", field(360), ".",
        ]
    else:
        request_parts = [
            "I request consideration for business financing of ", field(250),
            " in ", field(130), " to fund ", field(360), ". The proposed itemized use of funds is ",
            field(380), ", and the requested repayment period is ", field(180),
            ". Repayment is expected from ", field(330), ", and existing obligations are ", field(280), ".",
        ]
    y = draw_fillin_paragraph(draw, MARGIN, y, request_parts)
    y += 8
    y = draw_fillin_paragraph(
        draw,
        MARGIN,
        y,
        [
            "I enclose ", field(420), " in support of this request. I confirm that the information provided is accurate to the best of my knowledge and would welcome the opportunity to provide any further details required.",
        ],
    )
    y += 8
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Additional information / explanation:"])
    for _ in range(5):
        y = draw_fillin_paragraph(draw, MARGIN, y, ["", field(980)])
    y += 18
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Yours faithfully,"])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Signed by ", field(260), ", ", field(200), ", on behalf of ", field(300), "."])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Contact details: phone ", field(230), ", email ", field(350), "."])
    draw_footer(draw, audience, 4)
    pages.append(page)

    page, draw = start_page("05 / Recipient template", "Approval decision letter", audience, 5)
    draw.rounded_rectangle((MARGIN, 190, PAGE_W - MARGIN, 275), radius=14, fill=PALE_RED, outline=(238, 200, 200), width=2)
    draw_paragraph(
        draw,
        MARGIN + 20,
        207,
        "FOR THE RECEIVING ORGANIZATION TO COMPLETE AND ISSUE. Complete the dotted lines by hand. This is not an approval, license, loan offer, or commitment unless formally issued by an authorized representative.",
        FONT_TINY,
        INK,
        PAGE_W - 2 * MARGIN - 40,
        5,
    )

    y = 292
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Date: ", field(350)])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["From: ", field(600)])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["To: ", field(360), ", ", field(360)])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["", field(760)])
    y += 12
    draw.text((MARGIN, y), "RE: " + details["approval_subject"], font=FONT_BOLD, fill=BLUE)
    y += 48
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Dear ", field(300), ","])
    y += 10
    y = draw_fillin_paragraph(
        draw,
        MARGIN,
        y,
        [
            "We acknowledge receipt of your request dated ", field(220), " concerning ", field(390),
            ". Following review under our applicable procedures, our decision is indicated below.",
        ],
    )
    y += 8
    y = draw_fillin_paragraph(
        draw,
        MARGIN,
        y,
        [
            "Decision: ", ("choice", "Approved"), "  ", ("choice", "Approved subject to conditions"),
            "  ", ("choice", "Pending further information"), "  ", ("choice", "Not approved"),
        ],
    )
    y += 8
    y = draw_fillin_paragraph(
        draw,
        MARGIN,
        y,
        ["The decision regarding your ", details["request_label"], " is ", field(440), " (outcome, approved scope, amount, or reference)."],
    )
    y = draw_fillin_paragraph(
        draw,
        MARGIN,
        y,
        ["Any conditions or further information required are ", field(500), "."],
    )
    y = draw_fillin_paragraph(
        draw,
        MARGIN,
        y,
        ["This decision takes effect from ", field(210), " for ", field(190), ", under reference number ", field(250), "."],
    )
    y += 8
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Review notes / further information:"])
    for _ in range(5):
        y = draw_fillin_paragraph(draw, MARGIN, y, ["", field(980)])
    y += 8
    y = draw_paragraph(
        draw,
        MARGIN,
        y,
        details["approval_caveat"].replace("[organization]", "the receiving organization"),
        FONT_TINY,
        (94, 108, 126),
        PAGE_W - 2 * MARGIN,
        5,
    )
    y += 14
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Yours sincerely,"])
    y = draw_fillin_paragraph(draw, MARGIN, y, ["Authorized signatory: ", field(300), ", title / department: ", field(300), "."])
    draw_fillin_paragraph(draw, MARGIN, y, ["Official contact details: ", field(420), ", date: ", field(220), "."])
    draw_footer(draw, audience, 5)
    pages.append(page)
    return pages


def sponsor_pages():
    audience = "Sponsor partnership brief"

    page = new_page()
    draw = ImageDraw.Draw(page)
    draw.rectangle((0, 0, PAGE_W, 24), fill=TEAL)
    draw_brand(page, draw, "Partnership & sponsorship brief")
    draw.text((MARGIN, 207), "A digital marketplace for event services", font=FONT_H2, fill=BLUE)
    draw_paragraph(
        draw,
        MARGIN,
        270,
        "CURYENT is a Kenya-focused platform concept and working Flask application intended to help event clients discover service providers, request bookings, communicate, and share feedback.",
        FONT_BODY,
        INK,
        PAGE_W - 2 * MARGIN,
        10,
    )
    draw.rounded_rectangle((MARGIN, 415, PAGE_W - MARGIN, 565), radius=18, fill=PALE_BLUE, outline=RULE, width=2)
    draw.text((MARGIN + 26, 436), "The partnership opportunity", font=FONT_BOLD, fill=BLUE)
    draw_paragraph(
        draw,
        MARGIN + 26,
        478,
        "Support a more organized digital route between people planning events and local providers. A sponsor can help validate the service with users, strengthen provider onboarding, and fund clearly measured product-readiness work.",
        FONT_SMALL,
        INK,
        PAGE_W - 2 * MARGIN - 52,
    )

    facts_y = 590
    facts = [("5", "service categories in source"), ("7", "SQLite files referenced"), ("1", "shared booking journey")]
    gap = 18
    card_w = (PAGE_W - 2 * MARGIN - gap * 2) // 3
    for idx, (number, label) in enumerate(facts):
        x = MARGIN + idx * (card_w + gap)
        draw.rounded_rectangle((x, facts_y, x + card_w, facts_y + 120), radius=16, fill=WHITE, outline=RULE, width=2)
        draw.text((x + 22, facts_y + 12), number, font=get_font(42, True), fill=TEAL if idx != 1 else BLUE)
        draw_paragraph(draw, x + 22, facts_y + 66, label, FONT_TINY, (94, 108, 126), card_w - 44, 5)

    y = draw_section_title(draw, 755, "Why this can matter", "The proposition")
    card_gap = 18
    card_w = (PAGE_W - 2 * MARGIN - card_gap * 2) // 3
    cards = [
        ("For clients", "One place to search across DJs, venues, photographers, tent rentals, and caterers.", BLUE, PALE_BLUE),
        ("For providers", "Profiles, booking requests, messaging, and feedback can help providers present and manage their services.", TEAL, PALE_TEAL),
        ("For partners", "A practical pilot can test provider participation and customer needs before any wider rollout.", GOLD, PALE_GOLD),
    ]
    for idx, (title, body, accent, bg) in enumerate(cards):
        x = MARGIN + idx * (card_w + card_gap)
        draw_card(draw, (x, y + 20, x + card_w, y + 208), title, body, accent=accent, bg=bg, body_font=FONT_SMALL)

    draw.rounded_rectangle((MARGIN, 1100, PAGE_W - MARGIN, 1285), radius=16, fill=PALE_GOLD, outline=(238, 221, 175), width=2)
    draw.text((MARGIN + 24, 1122), "What we are asking a sponsor to discuss", font=FONT_BOLD, fill=INK)
    draw_paragraph(
        draw,
        MARGIN + 24,
        1164,
        "Support type and amount: [complete]   |   Pilot area and duration: [complete]   |   Agreed outcomes and sponsor recognition: [complete]",
        FONT_SMALL,
        INK,
        PAGE_W - 2 * MARGIN - 48,
        8,
    )
    draw_paragraph(
        draw,
        MARGIN,
        1330,
        f"Prepared {PREPARED_DATE} from a review of the project source and README. No user, provider, booking, revenue, or impact figures were supplied or independently verified. Complete the marked partnership terms and applicant contact details before sending as a formal proposal.",
        FONT_TINY,
        (94, 108, 126),
        PAGE_W - 2 * MARGIN,
        7,
    )
    draw_footer(draw, audience, 1)
    page1 = page

    page, draw = start_page("01 / Platform and partnership", "What CURYENT is building", audience, 2)
    y = draw_section_title(draw, 190, "The user journey", "Source-described capabilities")
    rows = [
        ("Discover", "Clients browse or search five event-service categories and review provider profiles."),
        ("Request", "A client submits a booking request with event details; a provider can accept or decline."),
        ("Coordinate", "Text chat and booking notifications support communication and status updates."),
        ("Learn", "Profiles, ratings, feedback, and social features are present in the source code."),
    ]
    y = draw_table(draw, MARGIN, y, [200, PAGE_W - 2 * MARGIN - 200], ["STAGE", "WHAT THE SOURCE DESCRIBES"], rows, FONT_SMALL, 15)
    y += 38
    y = draw_section_title(draw, y, "Possible partnership formats", "To agree together")
    options = [
        ("Pilot support", "Fund a defined, small-scale trial with a named location, user group, and success measures."),
        ("Provider enablement", "Support provider onboarding, profile completion, and practical digital-skills assistance."),
        ("Product readiness", "Support testing, security hardening, operational policies, and payment-flow verification."),
    ]
    card_gap = 18
    card_w = (PAGE_W - 2 * MARGIN - card_gap * 2) // 3
    for idx, (title, body) in enumerate(options):
        x = MARGIN + idx * (card_w + card_gap)
        draw_card(draw, (x, y + 12, x + card_w, y + 190), title, body, accent=[BLUE, TEAL, GOLD][idx], bg=WHITE, body_font=FONT_SMALL)
    y += 225
    y = draw_section_title(draw, y, "Agree measures before launch", "Do not substitute targets for results")
    measures = [
        "Providers onboarded and profiles completed",
        "Client registrations and active users in the pilot area",
        "Booking requests, accepted bookings, and completed events",
        "Provider and client feedback, including complaints resolved",
    ]
    for item in measures:
        y = draw_bullet(draw, MARGIN + 4, y, item, PAGE_W - 2 * MARGIN - 8, color=TEAL, font=FONT_SMALL) + 4
    draw_footer(draw, audience, 2)
    page2 = page

    page, draw = start_page("02 / Readiness and next steps", "A transparent path to partnership", audience, 3)
    y = draw_section_title(draw, 190, "Readiness items to close", "Source review, not a certification")
    readiness = [
        ("Provider data", "Some provider signup and listing/booking code paths use different SQLite databases; reconcile and test fresh-install and populated-data scenarios."),
        ("Security", "Move secrets into protected configuration, review OTP error handling, and document access, backup, and incident procedures."),
        ("Payments", "Verify real M-Pesa sandbox/production flows and payout operations; source includes a simulated fallback when payment settings are absent."),
        ("Operations", "Confirm payout scheduling, support responsibilities, provider terms, complaints handling, and the intended deployment setup."),
    ]
    y = draw_table(draw, MARGIN, y, [205, PAGE_W - 2 * MARGIN - 205], ["WORKSTREAM", "EVIDENCE / ACTION TO AGREE"], readiness, FONT_TINY, 13)
    y += 34
    y = draw_section_title(draw, y, "Information needed to finalize this brief", "Complete before external circulation")
    needed = [
        "Legal applicant name, registration status/number, and authorized contact",
        "Sponsor name, requested support, proposed pilot scope, and budget",
        "Baseline and target measures, with a plan for collecting and reporting results",
        "Current product/demo status and a verified public link or demonstration plan",
    ]
    for item in needed:
        y = draw_bullet(draw, MARGIN + 4, y, item, PAGE_W - 2 * MARGIN - 8, color=GOLD, font=FONT_SMALL) + 5
    y += 14
    draw.rounded_rectangle((MARGIN, y, PAGE_W - MARGIN, y + 145), radius=16, fill=PALE_RED)
    draw.text((MARGIN + 22, y + 17), "Evidence boundary", font=FONT_BOLD, fill=RED)
    draw_paragraph(
        draw,
        MARGIN + 22,
        y + 54,
        "The repository documents software features, not business traction or sponsor impact. The README lists a public site, but this report did not test it. Treat this as a discussion draft until the missing facts and operational evidence are added.",
        FONT_SMALL,
        INK,
        PAGE_W - 2 * MARGIN - 44,
        5,
    )
    draw_footer(draw, audience, 3)
    page3 = page
    return [page1, page2, page3, *correspondence_pages(audience)]


def licensing_pages():
    audience = "Licensing technical brief"

    page = new_page()
    draw = ImageDraw.Draw(page)
    draw.rectangle((0, 0, PAGE_W, 24), fill=TEAL)
    draw_brand(page, draw, "Licensing support / technical and operational description")
    draw.text((MARGIN, 207), "Technical & operational brief", font=FONT_H2, fill=BLUE)
    draw_paragraph(
        draw,
        MARGIN,
        270,
        "This document describes the CURYENT software as reflected in the reviewed source. It is intended as supporting product information for a licensing discussion—not as a license, compliance certificate, legal opinion, or proof that a particular authorization has been granted.",
        FONT_BODY,
        INK,
        PAGE_W - 2 * MARGIN,
        9,
    )
    draw.rounded_rectangle((MARGIN, 430, PAGE_W - MARGIN, 585), radius=18, fill=PALE_BLUE, outline=RULE, width=2)
    draw.text((MARGIN + 26, 450), "Service scope in the source", font=FONT_BOLD, fill=BLUE)
    draw_paragraph(
        draw,
        MARGIN + 26,
        490,
        "A web marketplace for event clients and service providers: DJs, venues, photographers, tent rentals, and caterers. The application includes provider discovery, booking requests, messaging, profiles, notifications, and feedback features.",
        FONT_SMALL,
        INK,
        PAGE_W - 2 * MARGIN - 52,
    )
    y = draw_section_title(draw, 635, "Applicant details to complete", "Required before submitting")
    fields = [
        ("Legal applicant / registered entity", "[Enter exact legal name and registration number]"),
        ("Requested license / authority", "[Identify the exact license and receiving authority]"),
        ("Responsible contact", "[Name, title, email, phone, and business address]"),
        ("Operating status and location", "[Describe current/pilot operations and geographic scope]"),
    ]
    y = draw_table(draw, MARGIN, y, [330, PAGE_W - 2 * MARGIN - 330], ["FIELD", "APPLICANT ENTRY"], fields, FONT_SMALL, 18)
    y += 35
    draw.rounded_rectangle((MARGIN, y, PAGE_W - MARGIN, y + 150), radius=16, fill=PALE_GOLD, outline=(238, 221, 175), width=2)
    draw.text((MARGIN + 22, y + 17), "Important scope limit", font=FONT_BOLD, fill=INK)
    draw_paragraph(
        draw,
        MARGIN + 22,
        y + 57,
        "The correct permit depends on the applicant’s actual activities and the authority’s requirements. Those details were not supplied, so this brief does not name a regulator or assert that CURYENT is licensed or exempt.",
        FONT_SMALL,
        INK,
        PAGE_W - 2 * MARGIN - 44,
        5,
    )
    draw_footer(draw, audience, 1)
    page1 = page

    page, draw = start_page("01 / Service description", "How the service and data flow", audience, 2)
    y = draw_section_title(draw, 190, "Typical platform journey", "As represented in the source")
    flow_rows = [
        ("1 · Discover", "Client searches or browses a provider category and profile."),
        ("2 · Request", "Client submits event details and a booking request."),
        ("3 · Respond", "Provider accepts or declines; the parties can exchange text messages."),
        ("4 · Pay / deliver", "Source includes M-Pesa STK Push and B2C payout integrations; activation and actual settlement depend on configuration and external accounts."),
        ("5 · Feedback", "Booking status, notifications, and feedback support post-request interaction."),
    ]
    y = draw_table(draw, MARGIN, y, [215, PAGE_W - 2 * MARGIN - 215], ["STAGE", "SYSTEM BEHAVIOR / LIMIT"], flow_rows, FONT_SMALL, 13)
    y += 34
    y = draw_section_title(draw, y, "Data categories evident in the source", "Confirm actual production practices")
    data_rows = [
        ("Account", "Usernames, phone numbers, roles, profile details, and authentication records."),
        ("Service activity", "Provider profiles, booking/event details, messages, notifications, ratings, and social relationships."),
        ("Media", "Profile images and photo posts; chat attachment controls do not implement file transfer."),
        ("Storage", "Seven SQLite database files are referenced; user information is copied into multiple feature databases."),
    ]
    y = draw_table(draw, MARGIN, y, [220, PAGE_W - 2 * MARGIN - 220], ["CATEGORY", "SOURCE-BASED DESCRIPTION"], data_rows, FONT_TINY, 11)
    y += 28
    draw_paragraph(
        draw,
        MARGIN,
        y,
        "The reviewed source does not establish retention periods, hosting geography, consent records, production access controls, or a full backup/incident process. The applicant should document these using actual operations and policies.",
        FONT_TINY,
        (94, 108, 126),
        PAGE_W - 2 * MARGIN,
        5,
    )
    draw_footer(draw, audience, 2)
    page2 = page

    page, draw = start_page("02 / Controls and evidence", "Items to verify for the application", audience, 3)
    y = draw_section_title(draw, 190, "Operational controls to evidence", "Not a claim of completed compliance")
    controls = [
        ("Credentials", "Source review found fixed application/admin credential patterns; secure configuration and rotation should be demonstrated without disclosing secrets."),
        ("OTP handling", "Review error paths and logs so one-time codes are not exposed when delivery fails."),
        ("Provider records", "Reconcile provider data written/read across databases; test the fresh-install and normal booking/listing paths."),
        ("Payments and payouts", "Show current provider agreements, live/sandbox status, reconciliation, refunds/disputes, and payout operating procedure."),
        ("Service boundaries", "Clarify which functions are live: text chat exists; call UI is simulated and attachment controls do not transfer files."),
    ]
    y = draw_table(draw, MARGIN, y, [215, PAGE_W - 2 * MARGIN - 215], ["AREA", "EVIDENCE / CLARIFICATION"], controls, FONT_TINY, 12)
    y += 30
    y = draw_section_title(draw, y, "Application evidence checklist", "Confirm against the relevant authority")
    checklist = [
        "Exact license category, regulator, applicant eligibility, forms, and fees",
        "Entity registration, ownership/authorized signatory, tax and business records as requested",
        "Terms of service, privacy notice, complaints/refunds process, and user support contacts",
        "Data-flow, retention, access, backup, incident-response, and supplier/payment-provider details",
        "Demonstration environment, test results, and proof of any required external approvals or contracts",
    ]
    for item in checklist:
        y = draw_bullet(draw, MARGIN + 4, y, item, PAGE_W - 2 * MARGIN - 8, color=TEAL, font=FONT_SMALL) + 3
    y += 10
    draw.rounded_rectangle((MARGIN, y, PAGE_W - MARGIN, y + 105), radius=16, fill=PALE_RED)
    draw.text((MARGIN + 22, y + 13), "Applicant responsibility", font=FONT_BOLD, fill=RED)
    draw_paragraph(
        draw,
        MARGIN + 22,
        y + 48,
        f"Prepared {PREPARED_DATE} as a repository-source summary only. Confirm applicable legal requirements directly with the relevant authority or qualified Kenyan counsel before filing.",
        FONT_SMALL,
        INK,
        PAGE_W - 2 * MARGIN - 44,
        5,
    )
    draw_footer(draw, audience, 3)
    page3 = page
    return [page1, page2, page3, *correspondence_pages(audience)]


def bank_pages():
    audience = "Bank financing discussion brief"

    page = new_page()
    draw = ImageDraw.Draw(page)
    draw.rectangle((0, 0, PAGE_W, 24), fill=TEAL)
    draw_brand(page, draw, "Bank financing / discussion brief")
    draw.text((MARGIN, 207), "Business & financing overview", font=FONT_H2, fill=BLUE)
    draw_paragraph(
        draw,
        MARGIN,
        270,
        "CURYENT is a Kenya-focused event-services marketplace project. Its software is intended to connect clients with event providers and support discovery, booking requests, communication, and feedback.",
        FONT_BODY,
        INK,
        PAGE_W - 2 * MARGIN,
        9,
    )
    draw.rounded_rectangle((MARGIN, 415, PAGE_W - MARGIN, 640), radius=18, fill=PALE_BLUE, outline=RULE, width=2)
    draw.text((MARGIN + 26, 436), "Financing request snapshot — complete with verified figures", font=FONT_BOLD, fill=BLUE)
    finance_fields = [
        ("Requested amount / currency", "[Enter amount and currency]"),
        ("Purpose and itemized budget", "[Enter specific use of funds]"),
        ("Tenure / repayment proposal", "[Enter requested term and repayment source]"),
    ]
    draw_table(draw, MARGIN + 24, 477, [305, PAGE_W - 2 * MARGIN - 48 - 305], ["ITEM", "APPLICANT ENTRY"], finance_fields, FONT_TINY, 9)
    y = draw_section_title(draw, 690, "Business model at a glance", "Based on source review")
    cards = [
        ("Customers", "People planning events who need to discover and request event services."),
        ("Supply", "DJs, venues, photographers, tent rentals, and caterers can create service profiles."),
        ("Platform", "The source includes booking, messaging, notifications, profiles, social, and payment integration code."),
    ]
    gap = 18
    card_w = (PAGE_W - 2 * MARGIN - gap * 2) // 3
    for idx, (title, body) in enumerate(cards):
        x = MARGIN + idx * (card_w + gap)
        draw_card(draw, (x, y + 16, x + card_w, y + 208), title, body, accent=[BLUE, TEAL, GOLD][idx], bg=WHITE, body_font=FONT_SMALL)
    draw.rounded_rectangle((MARGIN, 1128, PAGE_W - MARGIN, 1342), radius=16, fill=PALE_GOLD, outline=(238, 221, 175), width=2)
    draw.text((MARGIN + 24, 1150), "Credit assessment needs business evidence", font=FONT_BOLD, fill=INK)
    draw_paragraph(
        draw,
        MARGIN + 24,
        1194,
        "No verified revenue, transaction history, customer/provider counts, financial statements, legal-entity details, collateral, or repayment capacity were provided for this brief. This is a discussion document, not a completed loan application or a representation of ability to repay.",
        FONT_SMALL,
        INK,
        PAGE_W - 2 * MARGIN - 48,
        6,
    )
    draw_paragraph(
        draw,
        MARGIN,
        1395,
        f"Prepared {PREPARED_DATE} from a source review. The README lists a public site, but it was not independently tested for this report.",
        FONT_TINY,
        (94, 108, 126),
        PAGE_W - 2 * MARGIN,
        5,
    )
    draw_footer(draw, audience, 1)
    page1 = page

    page, draw = start_page("01 / Revenue and cashflow", "How bookings and money are described", audience, 2)
    y = draw_section_title(draw, 190, "Marketplace transaction flow", "Subject to actual configuration")
    flow = [
        ("Booking", "Client requests a provider; provider accepts or declines."),
        ("Client payment", "Source contains M-Pesa STK Push integration. A missing configuration can use a simulated initiation path."),
        ("Service", "Booking status and client/provider confirmation are represented in the application."),
        ("Provider payout", "Source contains B2C payout code; payout scheduling and WSGI operation require verification."),
    ]
    y = draw_table(draw, MARGIN, y, [210, PAGE_W - 2 * MARGIN - 210], ["STEP", "WHAT MUST BE VERIFIED"], flow, FONT_SMALL, 14)
    y += 36
    y = draw_section_title(draw, y, "Pricing logic visible in source", "Not evidence of realized income")
    draw.rounded_rectangle((MARGIN, y, PAGE_W - MARGIN, y + 180), radius=18, fill=PALE_GOLD, outline=(238, 221, 175), width=2)
    draw.text((MARGIN + 24, y + 20), "Base booking total in code: 1.8 × provider rate", font=FONT_BOLD, fill=BLUE)
    draw.text((MARGIN + 24, y + 62), "Platform charge recorded: 0.8 × provider rate", font=FONT_SMALL, fill=INK)
    draw_paragraph(
        draw,
        MARGIN + 24,
        y + 103,
        "Discount logic is also present. Reconcile this pricing with customer terms, provider agreements, taxes, payment fees, refunds, and actual ledger/bank records before relying on it in forecasts.",
        FONT_TINY,
        (94, 108, 126),
        PAGE_W - 2 * MARGIN - 48,
        5,
    )
    y += 210
    y = draw_section_title(draw, y, "Financial exhibits to attach", "Use actual records, not estimates presented as results")
    exhibits = [
        "Historical management accounts and bank statements",
        "Revenue and transaction reconciliation, with payment-provider statements",
        "Monthly cash-flow forecast with assumptions and downside case",
        "Itemized funding budget and supplier quotations",
    ]
    for item in exhibits:
        y = draw_bullet(draw, MARGIN + 4, y, item, PAGE_W - 2 * MARGIN - 8, color=TEAL, font=FONT_SMALL) + 3
    draw_footer(draw, audience, 2)
    page2 = page

    page, draw = start_page("02 / Credit readiness", "Documents and decisions for the bank", audience, 3)
    y = draw_section_title(draw, 190, "Complete the credit case", "Applicant information required")
    requirements = [
        ("Applicant", "Registered legal name, ownership, business address, authorized signatories, and operating history."),
        ("Loan", "Amount, currency, purpose, itemized costs, timing, proposed tenor, and repayment source."),
        ("Performance", "Verified customers/providers, completed bookings, revenue, costs, margins, and cash balances by period."),
        ("Repayment support", "Cash-flow forecast, existing debt, collateral/guarantees if applicable, and downside assumptions."),
        ("Operations", "Product demonstration, security/data policies, supplier contracts, and M-Pesa operating evidence."),
    ]
    y = draw_table(draw, MARGIN, y, [205, PAGE_W - 2 * MARGIN - 205], ["AREA", "WHAT TO PROVIDE"], requirements, FONT_TINY, 12)
    y += 34
    y = draw_section_title(draw, y, "Risks the lender should see addressed", "Current source-review findings")
    risks = [
        "Provider profile data is split across database paths; reconcile and test listings and bookings.",
        "Production secrets and OTP failure handling need a documented security remediation plan.",
        "Payment and payout integrations require environment-specific end-to-end testing and reconciliation.",
        "Support, complaints, refunds, business continuity, and actual operating costs need documented owners and procedures.",
    ]
    for item in risks:
        y = draw_bullet(draw, MARGIN + 4, y, item, PAGE_W - 2 * MARGIN - 8, color=GOLD, font=FONT_SMALL) + 4
    y += 12
    draw.rounded_rectangle((MARGIN, y, PAGE_W - MARGIN, y + 105), radius=16, fill=PALE_RED)
    draw.text((MARGIN + 22, y + 13), "Use as a starting point only", font=FONT_BOLD, fill=RED)
    draw_paragraph(
        draw,
        MARGIN + 22,
        y + 48,
        "A lender’s application form and credit requirements take precedence. Attach independently verifiable financial, registration, and operational evidence; do not treat source-code features as proof of revenue or repayment ability.",
        FONT_SMALL,
        INK,
        PAGE_W - 2 * MARGIN - 44,
        5,
    )
    draw_footer(draw, audience, 3)
    page3 = page
    return [page1, page2, page3, *correspondence_pages(audience)]


def save_pdf(filename, pages, title, subject):
    PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output = PDF_OUTPUT_DIR / filename
    pdf = pdf_canvas.Canvas(
        str(output),
        pagesize=(PAGE_W * PDF_SCALE, PAGE_H * PDF_SCALE),
        pageCompression=1,
    )
    pdf.setTitle(title)
    pdf.setAuthor("CURYENT project source review")
    pdf.setSubject(subject)
    pdf.setCreator("generate_stakeholder_pdfs.py")

    for page in pages:
        pdf.drawImage(ImageReader(page), 0, 0, PAGE_W * PDF_SCALE, PAGE_H * PDF_SCALE)
        pdf.showPage()
    pdf.save()
    print(f"Created {output.name} ({len(pages)} pages)")


def main():
    sponsor = sponsor_pages()
    save_pdf(
        "CURYENT_Sponsor_Partnership_Brief.pdf",
        sponsor,
        "CURYENT Sponsor Partnership Brief",
        "Marketplace proposition, partnership options, readiness, and evidence boundaries",
    )
    save_pdf(
        "CURYENT_Licensing_Technical_Brief.pdf",
        licensing_pages(),
        "CURYENT Licensing Technical Brief",
        "Source-based service, data, payment, and operational description for licensing discussion",
    )
    save_pdf(
        "CURYENT_Bank_Financing_Brief.pdf",
        bank_pages(),
        "CURYENT Bank Financing Discussion Brief",
        "Business model, financing fields, transaction flow, and lender evidence checklist",
    )


if __name__ == "__main__":
    main()