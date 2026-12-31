"""What an everyday task is really about, in the words the rules use.

People write "let users upload a picture", not "validate MIME types". Each topic links such phrases
to search words, most important first.
"""

from __future__ import annotations

import re

_TOPICS: list[tuple[str, str]] = [
    # Data
    (
        r"\b(?:sql|databases?|db|postgres\w*|mysql|sqlite|mariadb|orm|quer(?:y|ies))\b"
        r"|\b(?:search|filter|sort|look ?up|find)\b.{0,40}\b(?:by|for|in|orders?|customers?|users?|products?|records?|list)\b"
        r"|\b(?:insert|update|delete|select|fetch|save|store)\b.{0,30}\b(?:rows?|records?|tables?)\b",
        "parameterized sql sqli database",
    ),
    (r"\b(?:mongo\w*|nosql|ldap|dynamodb|firestore)\b", "nosql ldap operator injection"),
    (r"\b(?:csv|spreadsheets?|excel|xlsx)\b", "csv formula export"),
    # Files
    (
        r"\bupload\w*|\battach\w*|\b(?:accept|receive|submit)\b.{0,30}\b(?:files?|pdfs?|images?|photos?|documents?)\b"
        r"|\b(?:profile|avatar)\b.{0,12}\b(?:picture|photo|image)|\bavatars?\b",
        "file upload mime size webroot",
    ),
    (r"\b(?:un)?zip\w*|\btar\w{0,4}\b|\barchives?\b|\bextract\b.{0,20}\bfiles?\b", "zipslip archive"),
    (
        r"\bdownload\w*|\bserve\b.{0,20}\bfiles?\b|\bfile ?names?\b|\bpaths?\b|\bfiles? by\b",
        "path traversal dotdot",
    ),
    (r"\b(?:temp|tmp|temporary)\b", "tempfile tmp secure"),
    # People signing in
    (r"\b(?:jwt|access tokens?|refresh tokens?|bearer)\b", "jwt algorithm verification exp"),
    (
        r"\blog ?in\b|\bsign(?:ing)?[ -]?(?:in|up)\b|\bauthenticat\w*|\bpasswords?\b|\b(?:otp|2fa|mfa|passcode)\b|\btwo[- ]factor\b",
        "login bruteforce ratelimit authentication",
    ),
    (r"\bpasswords?\b|\bsign(?:ing)?[ -]?up\b|\bregist(?:er|ration)\b", "password argon2 bcrypt hash"),
    (
        r"\boauth\d?\b|\bsso\b|\b(?:with|using|via) (?:google|github|facebook|apple|microsoft|slack|okta)\b",
        "oauth state csrf",
    ),
    (r"\bcookies?\b|\bsessions?\b|\blogged[ -]in\b|\bremember\b.{0,20}\b(?:user|me|login)\b", "cookie session csrf httponly"),
    (
        r"\b(?:their|his|her|my|your) (?:own )?(?:\w+ )?(?:past |old |saved )?(?:bookings?|refunds?|subscriptions?|addresses|carts?|invoices?|orders?|files?|data|documents?|messages?|accounts?|profiles?|payments?|settings)\b"
        r"|\bowners?(?:hip)?\b|\bown\b|\bby id\b",
        "object-level authorization idor ownership",
    ),
    (
        r"\badmins?\b|\broles?\b|\bpermissions?\b|\bright to\b|\bmanagers?\b|\bapprov(?:e|al)\b|\brbac\b|\baccess control\b|\bdashboards?\b|\bprotected?\b",
        "authentication protected route role authz default-deny",
    ),
    (
        r"\b(?:reset|invite|verification|confirmation|magic|promo|coupon|random)\b.{0,20}\b(?:links?|codes?|tokens?|emails?|ids?)\b"
        r"|\bpassword reset\b|\breset\b.{0,20}\bpassword\b|\brandom\w*\b",
        "csprng random token",
    ),
    # The web
    (r"\bwebhooks?\b", "webhook replay hmac signature"),
    (r"\bcors\b|\b(?:another|other|different|cross)[ -](?:domain|origin|site)s?\b", "cors origin"),
    (
        r"\bredirect\w*|\b(?:send|return|take|bring)\b.{0,30}\bback to\b|\bnext url\b|\bcallback url\b",
        "open redirect url phishing",
    ),
    (
        r"\b(?:fetch|load|preview|scrape|crawl|import|download|open)\b.{0,40}\b(?:urls?|links?|web ?pages?|websites?)\b"
        r"|\burls?\b.{0,30}\b(?:users?|customers?)\b|\bssrf\b|\bproxy\b",
        "ssrf url metadata allowlist",
    ),
    (
        r"\b(?:call|request|fetch|connect|integrat\w*|use)\b.{0,40}\b(?:api|service|endpoint|server)\b|\bhttps?\b|\bhttpx?\b|\brequests\b",
        "timeout outbound http https",
    ),
    (r"\b(?:tls|ssl|certificates?)\b", "tls certificate verification"),
    (
        r"\binnerhtml\b|\bxss\b|\bhtml\b|\bmarkdown\b|\brich text\b|\b(?:show|display|render)\b.{0,30}\b(?:comments?|posts?|messages?|bios?|reviews?|descriptions?)\b",
        "xss html sanitization",
    ),
    (r"\b(?:jinja\w*|templates?|mustache|handlebars)\b", "ssti jinja template"),
    (
        r"\b(?:endpoint|route|api|form|request body|payload|post)\b.{0,30}\b(?:create|add|accept|for|to|that)\b|\bvalidat\w*|\bforms?\b",
        "validation request schemas",
    ),
    # Running and reading things
    (
        r"\b(?:subprocess|shell|command|terminal|exec|spawn|ffmpeg|imagemagick|pandoc|wkhtmltopdf)\b|\brun\b.{0,20}\b(?:program|script|binary|git)\b",
        "command subprocess shell exec",
    ),
    (r"\beval\b|\bformula\b|\bcalculator\b|\bplug-?ins?\b|\buser scripts?\b", "eval rce injection"),
    (r"\by[a]?ml\b", "yaml safeload"),
    (r"\b(?:xml|soap|rss|svg|saml)\b", "xml xxe defusedxml"),
    (r"\b(?:pickle|joblib|cache objects?)\b", "pickle rce"),
    (r"\bjson\b", "json depth serialize"),
    (r"\bregex\w*|\bregular expressions?\b", "regex redos"),
    # Secrets and encryption
    (
        r"\b(?:secrets?|api[ _-]?keys?|credentials?|\.env|env(?:ironment)? variables?|private keys?)\b",
        "secret hardcode env token",
    ),
    (r"\bencrypt\w*|\bdecrypt\w*|\baes\b|\bcipher\b", "aes gcm nonce iv encryption"),
    (r"\b(?:hash\w*|md5|sha-?1|checksums?)\b", "hash md5 sha1"),
    (r"\bsignatures?\b|\bhmac\b|\bsign(?:ed)? (?:urls?|requests?|payloads?)\b", "hmac signature"),
    # Packages, builds and running it
    (
        r"\b(?:install|add|upgrade|update|bump|new)\b.{0,30}\b(?:packages?|librar(?:y|ies)|dependenc(?:y|ies)|modules?)\b"
        r"|\b(?:npm|pip|yarn|pnpm|poetry|requirements|lockfile)\b",
        "dependencies pin lockfile typosquat",
    ),
    (r"\bdocker\w*|\bcontainers?\b|\bkubernetes\b|\bk8s\b", "docker image digest slim"),
    (r"\bgithub actions?\b|\bci\b|\bpipelines?\b|\bworkflow files?\b", "ci actions pin gitleaks"),
    (r"\bdebug\b|\bproduction\b|\bdeploy\w*", "debug prod config"),
    # Records
    (r"\blog(?:s|ging|ger)?\b(?! ?in)|\baudit\w*", "logging security audit pii redact"),
    (r"\berrors?\b|\bexceptions?\b|\bstack ?traces?\b", "exception stacktrace error"),
    (r"\bpii\b|\bpersonal data\b|\bgdpr\b|\bprivacy\b", "pii privacy logging"),
    # AI and streams
    (r"\b(?:llms?|gpt\S*|prompts?|chatbots?|openai|claude|gemini|ai agents?)\b", "llm prompt-injection schema budget timeout"),
    (r"\bkafka\b|\bstream(?:s|ing)?\b|\bconsumers?\b", "kafka schema tls"),
    (r"\brate[ -]?limit\w*|\blimit how\b|\bthrottl\w*|\bquotas?\b", "ratelimit quota"),
]  # fmt: skip
_COMPILED = [(re.compile(pattern), words) for pattern, words in _TOPICS]
_COMMON_WORDS = (
    "a an and are as at be by can do each every for from get has have in into is it its let make new "
    "not of on one or our out page people see set should show so some that the their them then they "
    "this to up us use used user users using want we when with without you your add build create "
    "write change update fix implement code app data value name list all any only never always avoid "
    "python typescript security rule"
)
_COMMON = frozenset(_COMMON_WORDS.split())


def find_topics(task: str) -> list[str]:
    """Search words for everything the task touches, in the order it mentions them."""
    low = task.lower()[:4000]
    found = [(m.start(), words) for pattern, words in _COMPILED if (m := pattern.search(low))]
    return [words for _, words in sorted(found, key=lambda pair: pair[0])]


def meaningful(tokens: list[str]) -> set[str]:
    return {t for t in tokens if t not in _COMMON and len(t) > 2}
