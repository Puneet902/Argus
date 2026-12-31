"""Turns an idea in everyday words into what has to be built, tested and checked before launch.

People describe what they want, not what can go wrong. "A site to sell my paintings" never mentions
sign-in, payments or refunds, but it needs all three. This fills in the rest, without an AI, so the
same idea always gives the same plan. The coding agent then writes the actual design.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Area:
    name: str
    words: str
    build: tuple[str, ...]
    tests: tuple[str, ...]
    launch: tuple[str, ...] = ()
    ask: str = ""
    brings: tuple[str, ...] = field(default=())  # Areas this one needs as well.


_AREAS = (
    Area(
        "Payments",
        r"\b(?:pay(?:s|ing|ments?)?|uber|airbnb|etsy|fiverr|rent\w*|hire|hiring|freelanc\w*|checkout|buy(?:s|ing)?|sell(?:s|ing)?|shop|store(?:front)?|e-?commerce|marketplace|"
        r"subscri\w+|invoices?|refunds?|donat\w+|tickets?|bookings?|pric(?:e|es|ing)|carts?|orders?)\b",
        (
            "Use a payment provider's own checkout page. Never touch or store card numbers.",
            "Work out every price on the server. Ignore prices sent by the browser.",
            "Mark an order as paid only from the provider's signed webhook, and handle each event once.",
        ),
        (
            "A changed price in the request is ignored",
            "The same payment event twice creates one order",
            "A failed or cancelled payment does not deliver anything",
        ),
        ("Switch the payment provider from test mode to live mode, and make one real purchase",),
        "What do people pay for, and can they get a refund?",
        ("Accounts",),
    ),
    Area(
        "Accounts",
        r"\b(?:log ?in|sign(?:ing)?[ -]?(?:in|up)|accounts?|users?|members?|customers?|profiles?|passwords?|friends?|teams?|"
        r"students?|teachers?|patients?|doctors?|clients?|employees?|community|social|dating|dashboards?|portal|saas)\b",
        (
            "Use a proven sign-in library or service. If you store passwords, hash them with Argon2 or bcrypt.",
            "Check on the server, for every request, that this person may see or change this exact record.",
            "Limit tries for sign-in, sign-up and password reset.",
        ),
        (
            "A visitor who isn't signed in gets nothing private",
            "One user can't open, change or delete another user's data by changing an id",
            "Too many wrong passwords are slowed down",
        ),
        ask="Who can sign in, and what may each kind of person do?",
    ),
    Area(
        "Admin",
        r"\b(?:admins?|moderat\w+|back ?office|staff|manage(?:r|rs|ment)?|approv\w+|roles?)\b",
        (
            "Check the role on the server for every admin action, and refuse by default.",
            "Keep a record of who did what.",
        ),
        ("A normal user is refused on every admin page and action",),
        ("Turn on two-step sign-in for every admin",),
        brings=("Accounts",),
    ),
    Area(
        "Uploads",
        r"\b(?:upload\w*|photos?|pictures?|images?|videos?|files?|documents?|pdfs?|avatars?|resumes?|attach\w*|gallery)\b",
        (
            "Check the size and the real type of every file, and give it a new random name.",
            "Store files outside the web folder, and check who may download each one.",
        ),
        ("A file that is too big, or a script renamed to .jpg, is refused",),
        ask="Which kinds of files, and how big?",
    ),
    Area(
        "User content",
        r"\b(?:comments?|posts?|blogs?|forum|reviews?|chat\w*|messag\w*|social|community|feed|notes?|bios?|wiki|dating)\b",
        (
            "Show text from users as text, not as HTML.",
            "Give people a way to report and remove content.",
        ),
        ("A comment with <script> in it shows up as plain text",),
        brings=("Accounts",),
    ),
    Area(
        "AI",
        r"\b(?:ai|llms?|gpt\S*|chat ?bots?|openai|claude|gemini|summari[sz]\w*|generat\w+|assistant|agents?)\b",
        (
            "Treat what the model says as untrusted text. Never run it or put it in a query.",
            "Keep the API key on the server, and set a limit per person and per day.",
        ),
        (
            "Text that tells the AI to ignore its rules changes nothing important",
            "A slow or failed AI answer shows a clear message",
        ),
        ("Set a monthly spending limit at the AI provider",),
        "What should happen when the AI is wrong?",
    ),
    Area(
        "Outside links",
        r"\b(?:urls?|links?|scrap\w+|crawl\w*|previews?|import\w*|rss|webhooks?|integrat\w+)\b",
        (
            "Before the server opens an address from a user, refuse internal ones, and set a time limit.",
            "Check the signature of every incoming webhook.",
        ),
        ("An address such as http://localhost or http://169.254.169.254 is refused",),
    ),
    Area(
        "Email and codes",
        r"\b(?:e?mails?|newsletters?|notif\w+|sms|otp|invit\w+|remind\w+|verif\w+)\b",
        (
            "Make codes and links with a secure random generator, for one use, and let them expire.",
            "Say the same thing whether an address exists or not.",
        ),
        ("An old or used code is refused",),
        ("Set up SPF, DKIM and DMARC so that emails arrive",),
    ),
    Area(
        "Private data",
        r"\b(?:health\w*|medical|patients?|doctors?|bank\w*|financ\w+|salar\w+|kids?|child\w*|students?|schools?|location|"
        r"address(?:es)?|phone|dating|legal|personal|private|diary|passports?)\b",
        (
            "Collect only what the feature needs. Keep it out of logs and web addresses.",
            "Let people download and delete their data.",
        ),
        ("Deleting an account removes its personal data",),
        ("Ask a lawyer which privacy laws apply to this data",),
        "Which countries are the users in?",
        ("Accounts",),
    ),
)
_WEBSITE = re.compile(
    r"\b(?:web ?sites?|web ?apps?|sites?|pages?|portal|dashboards?|platform|saas|apis?|servers?|backend|online|shop|store|"
    r"marketplace|blogs?|forum|apps?)\b",
    re.I,
)
_LOCAL = re.compile(
    r"\b(?:cli|command[ -]line|scripts?|library|package|desktop|extension|plugin|game)\b", re.I
)
# "A todo app" says nothing about accounts, but people expect to find their own list again.
_PERSONAL = re.compile(
    r"\b(?:apps?|tracker|planner|organi[sz]er|platform|clone|(?:to-?do|wish)[ -]?lists?)\b", re.I
)
_ALWAYS_BUILD = (
    "Check all input on the server, and pass values to the database as parameters.",
    "Keep secrets in environment variables. Add .env to .gitignore before the first commit.",
)
_ALWAYS_TESTS = ("The main thing a user came to do works from start to finish",)
_WEB_LAUNCH = (
    "Turn debug mode off and use HTTPS everywhere",
    "Send the headers Content-Security-Policy, HSTS and X-Content-Type-Options",
    "Set a request limit, for example in Cloudflare or Vercel",
    "Back up the database, and try restoring it once",
    "Get an alert when the site is down or errors go up",
)
_MOST_QUESTIONS = 3


@dataclass(frozen=True)
class Plan:
    areas: list[str]
    assumed: list[str]  # Not mentioned, but needed by something that was.
    questions: list[str]
    build: list[str]
    tests: list[str]
    launch: list[str]


def make_plan(idea: str) -> Plan:
    text = idea[:4000]
    said = [a.name for a in _AREAS if re.search(a.words, text, re.I)]
    by_name = {a.name: a for a in _AREAS}
    needed = {b for name in said for b in by_name[name].brings} - set(said)
    # A tool for one person's own computer has no accounts to protect.
    local = bool(_LOCAL.search(text)) and not _WEBSITE.search(text)
    if local:
        needed, said = set(), [name for name in said if name == "AI"]
    elif "Accounts" not in said and _PERSONAL.search(text):
        needed.add("Accounts")
    areas = [a for a in _AREAS if a.name in said or a.name in needed]
    launch = [step for a in areas for step in a.launch]
    return Plan(
        areas=[a.name for a in areas],
        assumed=[a.name for a in areas if a.name in needed],
        questions=[a.ask for a in areas if a.ask][:_MOST_QUESTIONS],
        build=[*_ALWAYS_BUILD, *(step for a in areas for step in a.build)],
        tests=[*_ALWAYS_TESTS, *(test for a in areas for test in a.tests)],
        launch=launch if local else [*_WEB_LAUNCH, *launch],
    )
