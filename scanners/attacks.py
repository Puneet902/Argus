"""Finds the code mistakes behind well-known attacks on logins, tokens, proxies and parsers.

A check here may need the rest of the file: a WebSocket server is fine when something in the file
looks at the origin. When only part of a file is known, as in a diff, that proof can be out of
sight. So whatever rests on something *missing* is a warning, and only code that is wrong by
itself blocks a commit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from contracts.domain import RiskArea, Severity, StaticFinding
from contracts.interfaces import StaticScanner
from scanners.static_scanners import (
    _COMMENT,
    _FROM_REQUEST,
    _JOIN_CHARS,
    _PROSE,
    _REQ,
    _Flow,
    _statement,
)

_JS = r"\.(?:[cm]?[jt]sx?|vue|svelte)$"
_PY = r"\.py$"
_JVM = r"\.(?:java|kt)$"
_CODE = r"\.(?:[cm]?[jt]sx?|vue|svelte|py|rb|php|go|java|kt|cs)$"
_CONF = r"\.conf(?:\.\w+)?$|(?:^|/)nginx[^/]*$"
_ANY = r""


@dataclass(frozen=True)
class Attack:
    """`find` is looked for in one statement, `needs` and `unless` anywhere in the file."""

    rule_id: str
    files: str
    hints: tuple[str, ...]  # Skip the check unless the file has one of these words (lower case).
    find: str
    severity: Severity
    area: RiskArea
    message: str
    needs: str = ""
    unless: str = ""
    any_case: bool = False


# One character or class in a regex, then the same thing repeated or optional.
_ATOM = r"(?:\[(?:\\.|[^\]\\]){1,60}\]|\\[wWsSdD]|\\?[\w. ,-])"
_LOOP_IN_LOOP = (
    rf"\((?:\?:|\?P?<\w{{1,30}}>)?(?:{_ATOM}[?*]){{0,4}}{_ATOM}[+*](?:{_ATOM}[?*]){{0,4}}\)"
    r"(?:[+*]|\{\d+,\d*\})"
)
_JWT_KEYLIKE = r"\w{0,30}(?:[pP]ublic|PUBLIC|[pP]ub|PUB)_?(?:[kK]ey|KEY)\w{0,20}"
_RANDOM_KEY = r"(?:RS|ES|PS)(?:256|384|512)|EdDSA"
_FORWARDED = r"x[-_]forwarded[-_]"
_TEMPLATES = (
    r"(?:\bjinja2\.Template|(?<![\w.])Template|\bfrom_string|\bejs\.render|\bpug\.(?:compile|render)"
    r"|\b[Hh]andlebars\.compile|\b\w{0,20}\.renderString|(?<![\w$])_\.template|\bmustache\.render"
    r"|\bcreateTemplate|\bERB\.new)"
)

ATTACKS: tuple[Attack, ...] = (
    Attack(
        "BCRYPT-LONG",
        _CODE,
        ("bcrypt",),
        r"\bbcrypt\w{0,20}(?:\.\w{1,30}){0,2}\(\s*\(?\s*(?:"
        r"[\w.]{1,60}\s*\+\s*[\w.'\"]"
        r"|`[^`]{0,200}?\$\{[^`]{0,200}?\$\{"
        r"|[fF](['\"])(?:(?!\1).){0,200}?\{(?:(?!\1).){0,200}?\{)",
        Severity.HIGH,
        RiskArea.AUTH,
        "bcrypt ignores everything after 72 bytes, so a long username can push the password out. "
        "Hash the password alone.",
    ),
    Attack(
        "SAML-UNSIGNED",
        _ANY,
        ("saml", "assertions"),
        r"\bwant_?assertions_?(?:or_?response_?)?signed['\"]?\s*[:=]\s*false\b",
        Severity.HIGH,
        RiskArea.AUTH,
        "Unsigned SAML logins are accepted, so anyone can write their own. Require a signature.",
        unless=r"(?i)want_?(?:authn_?)?(?:response|messages?)_?signed['\"]?\s*[:=]\s*true\b",
        any_case=True,
    ),
    Attack(
        "SAML-UNSIGNED",
        _CODE,
        ("samlresponse",),
        r"(?:b64decode|Buffer\.from|\batob|base64_decode|decode64)\([^)]{0,120}SAMLResponse",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "This reads a SAML login by hand. Use a SAML library that checks its signature.",
        unless=r"(?i)signxml|verif|check_?signature|validate|node-saml|onelogin|xmlsec|pysaml2",
        any_case=True,
    ),
    Attack(
        "MS-EMAIL-LOGIN",
        _CODE,
        ("email", "upn", "preferred_username"),
        r"\b(?:find\w{0,30}|get\w{0,30}|filter(?:_by)?|where|first|upsert|query\w{0,20})\("
        r".{0,160}?\b(?:claims|payload|decoded|profile|id_?token\w{0,20}|user_?info|token)\b"
        r"(?:\.get\(\s*|\.|\?\.|\[\s*)['\"]?(?:email|upn|preferred_username)\b",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "Anyone can set the email in their own Microsoft tenant. Find the user by `tid` and `oid`.",
        needs=r"(?i)microsoftonline|\bmsal\b|azure_?-?ad|\bentra\b|graph\.microsoft",
        unless=r"xms_edov|\boid\b|\btid\b",
    ),
    Attack(
        "EMAIL-LINKING",
        _JS,
        ("allowdangerousemailaccountlinking",),
        r"\ballowDangerousEmailAccountLinking\s*:\s*true\b",
        Severity.HIGH,
        RiskArea.AUTH,
        "Anyone who can put your email on their account elsewhere can sign in as you.",
    ),
    Attack(
        "GRAPHQL-ALIAS",
        _CODE,
        ("graphql", "apolloserver", "createyoga", "strawberry"),
        r"\bnew\s+ApolloServer(?:<[^>]{0,60}>)?\(|\bgraphqlHTTP\(|\bcreateYoga\("
        r"|\bstrawberry\.(?:federation\.)?Schema\(|\bGraphQLView\.as_view\(",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "One GraphQL request can try thousands of login codes by using aliases. Limit aliases, "
        "and count attempts per account.",
        unless=r"(?i)alias|complexity|\bcost|armor",
    ),
    Attack(
        "GRAPHQL-ALIAS",
        _CODE,
        ("batch",),
        r"\ballowBatchedHttpRequests\s*:\s*true|\bbatch(?:ing)?\s*=\s*True\b.{0,80}graphiql"
        r"|\bgraphiql\b.{0,80}\bbatch(?:ing)?\s*=\s*True\b",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "One request can hold many GraphQL calls and get past a rate limit. Turn batching off or "
        "count each call.",
    ),
    Attack(
        "OTP-REPLAY",
        _CODE,
        ("totp", "authenticator", "otplib"),
        r"\bTOTP\([^\n]{0,120}\)\.verify\(|\b\w{0,20}totp\w{0,20}\.(?:verify(?:Delta)?|check|validate)\("
        r"|\bauthenticator\.(?:verify|check)\(|\btotp\.Validate(?:Custom)?\(",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "A login code stays valid for 30 seconds or more, so a stolen one works again. Remember "
        "the last code used and refuse it.",
        unless=r"(?i)last_?(?:used|otp|totp|counter|step|code|time_?step)|used_?(?:codes?|otps?|totps?|at|steps?)"
        r"|replay|already_?used|setnx|\bnx\s*[=:]",
    ),
    Attack(
        "REGEX-FREEZE",
        r"\.(?:[cm]?[jt]sx?|vue|svelte|py|rb|php|java|kt|cs)$",
        ("re.", "regex", "/", "pattern"),
        r"(?:\bre\.(?:compile|match|search|fullmatch|sub|split|findall|finditer)\(\s*[rRuU]{0,2}['\"]"
        r"|\bRegExp\(\s*(?:String\.raw)?['\"`]|\bPattern\.compile\(\s*\"|\bnew Regex\(\s*@?\""
        r"|(?:[=(,:!&|?]|\breturn)\s*/(?![/*])|\bpreg_\w{1,20}\(\s*['\"])"
        rf"[^\n]{{0,300}}?{_LOOP_IN_LOOP}",
        Severity.MEDIUM,
        RiskArea.INPUT,
        "This pattern repeats something that already repeats, so a short text can freeze the "
        "server. Remove one of the two.",
        needs=_LOOP_IN_LOOP,
    ),
    Attack(
        "REGEX-FREEZE",
        _CODE,
        ("re.", "regexp("),
        r"\b(?:re\.(?:compile|match|search|fullmatch|sub|findall)|RegExp)\(\s*(?!re\.escape|escape)"
        + _REQ,
        Severity.MEDIUM,
        RiskArea.INPUT,
        "A visitor chooses this pattern and can pick one that freezes the server. Escape it first.",
    ),
    Attack(
        "JWT-KEY-MIX",
        _CODE,
        ("algorithms",),
        rf"\balgorithms['\"]?\s*[:=]\s*[\[(](?=[^\])]{{0,200}}['\"]HS\d{{3}})(?=[^\])]{{0,200}}['\"](?:{_RANDOM_KEY}))",
        Severity.HIGH,
        RiskArea.AUTH,
        "Accepting HS and RS tokens together lets anyone sign one with your public key. Allow one "
        "kind only.",
    ),
    Attack(
        "JWT-KEY-MIX",
        _CODE,
        ("algorithms", "alg"),
        r"\balgorithms?['\"]?\s*[:=]\s*\[?\s*(?:\w{0,20}header\w{0,20}|jwt\.get_unverified_header\([^)]{0,60}\))"
        r"(?:\.get\(\s*|\.|\[\s*)['\"]?alg\b",
        Severity.HIGH,
        RiskArea.AUTH,
        "The token itself chooses how it is checked, so anyone can forge one. Write the algorithm "
        "in your code.",
    ),
    Attack(
        "JWT-KEY-MIX",
        _JS,
        ("jwt.verify", "jsonwebtoken"),
        rf"\b(?:jwt|jsonwebtoken)\.verify\(\s*[^,()]{{1,80}},\s*{_JWT_KEYLIKE}\s*(?:\)|,(?!\s*\{{[^}}]{{0,200}}algorithms))",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "Without a list of algorithms, a token signed with your public key may pass. Add "
        'algorithms: ["RS256"].',
    ),
    Attack(
        "HTTP-SMUGGLE",
        _ANY,
        ("insecurehttpparser", "insecure-http-parser", "dangerous", "unsafe", "accept-"),
        r"\binsecureHTTPParser\s*:\s*true|--insecure-http-parser\b|\btolerate_dangerous_framing\s*=\s*True"
        r"|\bheader_map\s*=\s*['\"]dangerous|\bHttpProtocolOptions\s+Unsafe"
        r"|\boption\s+accept-invalid-http-request|\baccept-unsafe-violations-in-http-request",
        Severity.HIGH,
        RiskArea.NETWORK,
        "Broken requests are accepted, so an attacker can hide a second request from your proxy. "
        "Use the strict parser.",
        any_case=True,
    ),
    Attack(
        "HTTP-SMUGGLE",
        _CODE,
        ("transfer-encoding",),
        r"['\"]content-length['\"]\s*[:,].{0,200}?['\"]transfer-encoding['\"]"
        r"|['\"]transfer-encoding['\"]\s*[:,].{0,200}?['\"]content-length['\"]\s*:",
        Severity.MEDIUM,
        RiskArea.NETWORK,
        "Two lengths for one message let a proxy and a server disagree on where it ends. Send one.",
        unless=r"(?i)hop.?by.?hop|\bdelete\b|\.pop\(|exclude|skip|strip",
        any_case=True,
    ),
    Attack(
        "HOST-TRUST",
        _CODE,
        ("forwarded", "x-original-url", "x-rewrite-url"),
        rf"(?:\[\s*|\bget\w{{0,10}}\(\s*|\bheader\(\s*)['\"](?:http_)?(?:{_FORWARDED}(?:host|scheme|server|prefix)"
        r"|x[-_](?:original|rewrite)[-_]url)['\"]",
        Severity.MEDIUM,
        RiskArea.NETWORK,
        "A visitor can send this header and poison a cache or a reset link. Use an address from "
        "your settings.",
        unless=r"(?i)allowed_?hosts|allow_?list|trusted_?(?:hosts|prox)",
        any_case=True,
    ),
    Attack(
        "HOST-TRUST",
        _CODE,
        ("host",),
        r"https?://['\"]?\s*(?:\+\s*|\$?\{\s*)(?:req|request)\.(?:headers\.(?:host\b|get\(\s*['\"]host)"
        r"|headers\[\s*['\"]host|get\(\s*['\"]host|hostname\b|host\b)|^\s*USE_X_FORWARDED_HOST\s*=\s*True",
        Severity.MEDIUM,
        RiskArea.NETWORK,
        "A visitor chooses the Host header, so this link can point to their site. Use an address "
        "from your settings.",
        unless=r"(?i)allowed_?hosts|allow_?list|trusted_?(?:hosts|prox)",
        any_case=True,
    ),
    Attack(
        "FAKE-IP",
        _CODE,
        ("forwarded", "x-real-ip", "client-ip", "trust proxy", "trustproxy"),
        r"(?:\[\s*|\bget\w{0,10}\(\s*|\bheader\(\s*)['\"](?:http_)?(?:x[-_]forwarded[-_]for|x[-_]real[-_]ip"
        r"|x[-_]client[-_]ip|true[-_]client[-_]ip)['\"](?!.{0,80}(?:\[-1\]|\.pop\(|\.at\(-))"
        r"|['\"]trust proxy['\"]\s*,\s*true\b|\btrustProxy\s*:\s*true\b",
        Severity.MEDIUM,
        RiskArea.NETWORK,
        "A visitor can send a new address each time and get past a rate limit. Trust this only "
        "from your own proxy.",
        unless=r"(?i)trusted_?prox|proxy_?count|num_?proxies|proxyfix|trusted_?hops",
        any_case=True,
    ),
    Attack(
        "RLS-VIEW",
        r"\.sql$",
        ("create",),
        r"\bcreate\s+(?:or\s+replace\s+)?(?:temp(?:orary)?\s+)?(?:recursive\s+)?view\s+(?!.{0,200}security_invoker)",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "A view skips row level security and can show everyone's rows. Add WITH (security_invoker "
        "= true).",
        needs=r"(?i)row\s+level\s+security|create\s+policy|\bauth\.uid\(|\bto\s+(?:anon|authenticated)\b",
        unless=r"(?i)security_invoker",
        any_case=True,
    ),
    Attack(
        "TIMING-ENV",
        _CODE,
        ("env", "settings", "config"),
        r"(?<![=!<>])[!=]={1,2}\s*[`'\"]?(?:Bearer \$\{)?(?:process\.env\.|import\.meta\.env\.|os\.environ\S{0,3}['\"]|os\.getenv\(['\"]|settings\.|config\.)"
        r"\w{0,40}(?:TOKEN|SECRET|API_?KEY|PASSWORD)\b"
        r"|\b(?:process\.env\.|settings\.|config\.)\w{0,40}(?:TOKEN|SECRET|API_?KEY|PASSWORD)\s*[!=]={1,2}"
        r"\s*(?!(?:None|null|undefined|['\"]{2}))[\w.]",
        Severity.MEDIUM,
        RiskArea.CRYPTO,
        "The time this takes tells an attacker how much of a guess is right. Use "
        "hmac.compare_digest or timingSafeEqual.",
    ),
    Attack(
        "CBC-ORACLE",
        _CODE,
        ("cbc",),
        r"\bmodes\.CBC\(|\bMODE_CBC\b|['\"]aes-(?:128|192|256)-cbc['\"]|['\"]AES/CBC/PKCS\dPadding['\"]"
        r"|\bNewCBCDecrypter\(|\bCipherMode\.CBC\b",
        Severity.MEDIUM,
        RiskArea.CRYPTO,
        "CBC alone doesn't notice changed data, so an attacker can read it byte by byte. Use "
        "AES-GCM.",
        unless=r"(?i)hmac|\bgcm\b|fernet|\bmac\b",
    ),
    Attack(
        "ECB-MODE",
        _CODE,
        ("ecb",),
        r"\bmodes\.ECB\(|\bMODE_ECB\b|['\"]aes-(?:128|192|256)-ecb['\"]|['\"]AES/ECB/|\bCipherMode\.ECB\b",
        Severity.HIGH,
        RiskArea.CRYPTO,
        "ECB hides nothing about repeated data and lets blocks be swapped. Use AES-GCM.",
    ),
    Attack(
        "PROTO-POLLUTE",
        _JS,
        ("merge", "defaultsdeep", "extend", "setwith", "_.set"),
        r"(?:\b(?:_|lodash)\.(?:merge|mergeWith|defaultsDeep|set|setWith)|(?<![\w.])(?:deep)?[mM]erge(?:Deep)?|\$\.extend)"
        r"\([^;]{0,160}?" + _REQ,
        Severity.HIGH,
        RiskArea.INPUT,
        "A visitor can send `__proto__` and change every object in your program. Copy only the "
        "fields you expect.",
        unless=r"__proto__",
    ),
    Attack(
        "PROTO-POLLUTE",
        _JS,
        ("merge", "extend", "assign", "copy"),
        r"\b(\w{1,40})\[(\w{1,40})\]\s*=\s*\w{0,30}(?:[mM]erge|[eE]xtend|[aA]ssign|[cC]opy)\w{0,30}\(\s*\1\[\2\]",
        Severity.MEDIUM,
        RiskArea.INPUT,
        "A key named `__proto__` changes every object in your program. Skip `__proto__`, "
        "`constructor` and `prototype`.",
        unless=r"__proto__|Object\.create\(\s*null|\bnew Map\(",
    ),
    Attack(
        "TEMPLATE-CODE",
        _CODE,
        ("template", "from_string", "ejs", "pug", "handlebars", "renderstring", "mustache", "erb"),
        _TEMPLATES + r"\(\s*[^,;)]{0,80}?" + _REQ,
        Severity.CRITICAL,
        RiskArea.INPUT,
        "Text from a visitor becomes a template, which can run code on the server. Pass it as a "
        "value instead.",
    ),
    Attack(
        "XXE",
        _CODE,
        ("noent", "load_dtd", "no_network", "external", "xmlurlresolver", "dtdprocessing"),
        r"\bnoent\s*:\s*true|\bLIBXML_NOENT\b|\bload_dtd\s*=\s*True|\bno_network\s*=\s*False"
        r"|\bfeature_external_[gp]es\s*,\s*(?:True|1)\b|\bnew XmlUrlResolver\(|\bDtdProcessing\.Parse\b",
        Severity.HIGH,
        RiskArea.INPUT,
        "An XML file could read other files on this computer. Turn external entities off.",
    ),
    Attack(
        "XXE",
        _JVM,
        ("factory",),
        r"\b(?:DocumentBuilderFactory|SAXParserFactory|XMLInputFactory)\.new(?:Instance|Factory|DefaultInstance)\(",
        Severity.MEDIUM,
        RiskArea.INPUT,
        "Java reads outside files from XML unless you stop it. Set disallow-doctype-decl to true.",
        unless=r"disallow-doctype-decl|SUPPORT_DTD|ACCESS_EXTERNAL_DTD|IS_SUPPORTING_EXTERNAL_ENTITIES",
    ),
    Attack(
        "WS-ORIGIN",
        _CODE,
        ("websocket", "checkorigin", "setallowedorigin"),
        r"\bnew\s+(?:WebSocket\.Server|WebSocketServer|WSServer)\(|@\w{1,30}\.websocket\(|\bwebsockets\.serve\(",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "Any website can open this connection with your visitor's login. Check the Origin header.",
        unless=r"(?i)origin|bearer|ticket",
    ),
    Attack(
        "WS-ORIGIN",
        _CODE,
        ("checkorigin", "setallowedorigin"),
        r"\bCheckOrigin\s*[:=]\s*func\([^)]{0,80}\)\s*bool\s*\{\s*return true\b"
        r"|\bsetAllowedOrigin(?:s|Patterns)\(\s*\"\*\"",
        Severity.HIGH,
        RiskArea.AUTH,
        "Any website can open this connection with your visitor's login. List the sites you trust.",
    ),
    Attack(
        "NAME-TWIN",
        _CODE,
        ("username", "user_name", "nickname", "handle"),
        r"\b(?:user_?name|nick_?name|handle)\w{0,20}['\"\])]{0,3}\s*(?:=(?!=)|:)[^;]{0,120}?"
        r"(?:user_?name|nick_?name|handle)\w{0,20}['\"\])]{0,3}(?:\.(?:trim|strip)\(\))?"
        r"\.(?:lower|casefold|toLowerCase|toLocaleLowerCase|downcase)\b",
        Severity.MEDIUM,
        RiskArea.AUTH,
        "Two names that look the same can be different in Unicode, so someone can copy a user. "
        "Allow only simple letters, or normalize with NFKC first.",
        unless=r"(?i)nfkc|\.normalize\(|isascii|\ba-z0-9|\[a-z|\\w[+{\]]",
        any_case=True,
    ),
    Attack(
        "HTTP2-RESET",
        _CONF,
        ("http2_max_concurrent_streams", "keepalive_requests"),
        r"\bhttp2_max_concurrent_streams\s+\d{4,}|\bkeepalive_requests\s+\d{6,}",
        Severity.MEDIUM,
        RiskArea.NETWORK,
        "Limits this high let one visitor flood the server with cancelled HTTP/2 requests. Stay "
        "near the defaults.",
    ),
)
_COMPILED = tuple(
    (
        a,
        re.compile(a.files, re.I),
        re.compile(a.find, re.I if a.any_case else 0),
        re.compile(a.needs) if a.needs else None,
        re.compile(a.unless) if a.unless else None,
    )
    for a in ATTACKS
)


@dataclass(frozen=True)
class Old:
    """A package with a known hole. Each fix also covers later releases of the same branch."""

    rule_id: str
    fixed: tuple[str, ...]
    problem: str
    severity: Severity = Severity.MEDIUM


_RESET = "a flood of cancelled HTTP/2 requests can stop the server (CVE-2023-44487)"
_JETTY = Old("HTTP2-RESET", ("9.4.53", "10.0.17", "11.0.17"), _RESET)
# Checked against osv.dev in January 2027. Names are lower case.
OLD: dict[str, Old] = {
    "golang.org/x/net": Old("HTTP2-RESET", ("0.17.0",), _RESET),
    "google.golang.org/grpc": Old("HTTP2-RESET", ("1.56.3", "1.57.1", "1.58.3"), _RESET),
    "netty-codec-http2": Old("HTTP2-RESET", ("4.1.100",), _RESET),
    "tomcat-embed-core": Old("HTTP2-RESET", ("8.5.94", "9.0.81", "10.1.14"), _RESET),
    "http2-server": _JETTY,
    "http2-common": _JETTY,
    "image:node": Old("HTTP2-RESET", ("18.18.2", "20.8.1"), _RESET),
    "image:golang": Old("HTTP2-RESET", ("1.20.10", "1.21.3"), _RESET),
    "xml-crypto": Old(
        "SAML-UNSIGNED",
        ("2.1.6", "3.2.1", "6.0.1"),
        "a forged SAML login can pass (CVE-2025-29774)",
        Severity.HIGH,
    ),
    "samlify": Old(
        "SAML-UNSIGNED",
        ("2.10.0",),
        "a forged SAML login can pass (CVE-2025-47949)",
        Severity.HIGH,
    ),
    "@node-saml/node-saml": Old(
        "SAML-UNSIGNED",
        ("5.1.0",),
        "a forged SAML login can pass (CVE-2025-54419)",
        Severity.HIGH,
    ),
    "ruby-saml": Old(
        "SAML-UNSIGNED",
        ("1.18.0",),
        "a forged SAML login can pass (CVE-2025-25291)",
        Severity.HIGH,
    ),
    "jsonwebtoken": Old(
        "JWT-KEY-MIX", ("9.0.0",), "forged login tokens can pass (CVE-2022-23540)", Severity.HIGH
    ),
    "pyjwt": Old(
        "JWT-KEY-MIX", ("2.14.0",), "a token signed with your public key can pass (CVE-2026-102268)"
    ),
    "python-jose": Old(
        "JWT-KEY-MIX", ("3.4.0",), "a token signed with your public key can pass (CVE-2024-33663)"
    ),
    "gunicorn": Old(
        "HTTP-SMUGGLE",
        ("22.0.0",),
        "a hidden second request can get past your proxy (CVE-2024-1135)",
    ),
    "h11": Old(
        "HTTP-SMUGGLE",
        ("0.16.0",),
        "a hidden second request can get past your proxy (CVE-2025-43859)",
    ),
    "lodash": Old(
        "PROTO-POLLUTE", ("4.17.23",), "a visitor can change every object (CVE-2025-13465)"
    ),
}
_V = r"v?(\d{1,6}(?:\.\d{1,6}){1,3})"
# (file name, pattern with the package and its version)
_VERSIONS = (
    (
        re.compile(r"(?:^|/)[^/]*(?:requirements|constraints)[^/]*\.(?:txt|in)$", re.I),
        re.compile(rf"^\s*([\w.-]+)(?:\[[^\]]*\])?\s*==\s*{_V}"),
    ),
    (
        re.compile(r"(?:^|/)pyproject\.toml$", re.I),
        re.compile(rf"['\"]([\w.-]+)(?:\[[^\]]*\])?\s*==\s*{_V}"),
    ),
    (
        re.compile(r"(?:^|/)package\.json$", re.I),
        re.compile(rf"^\s*\"(@?[\w./-]+)\"\s*:\s*\"([\^~]?){_V}\""),
    ),
    (re.compile(r"(?:^|/)go\.mod$", re.I), re.compile(rf"^\s*(?:require\s+)?([\w./-]+)\s+{_V}")),
    (re.compile(r"\.gradle(?:\.kts)?$", re.I), re.compile(rf"['\"][\w.-]+:([\w.-]+):{_V}")),
    (re.compile(r"(?:^|/)Gemfile$", re.I), re.compile(rf"\bgem\s+['\"]([\w-]+)['\"],\s*['\"]{_V}")),
    (
        re.compile(r"(?:^|/)[^/]*Dockerfile[^/]*$", re.I),
        re.compile(
            rf"^\s*FROM\s+(?:--\S+\s+)?(?:docker\.io/)?(?:library/)?(node|golang):{_V}", re.I
        ),
    ),
)
_POM = re.compile(r"(?:^|/)pom\.xml$", re.I)
_POM_NAME = re.compile(r"<artifactId>\s*([\w.-]+)\s*</artifactId>")
_POM_VERSION = re.compile(rf"<version>\s*{_V}")


def _numbers(version: str) -> tuple[int, ...]:
    parts = tuple(int(p) for p in version.split("."))
    return (*parts, 0, 0)[:3] if len(parts) < 3 else parts[:3]


def is_old(version: str, fixed: tuple[str, ...], floats: str = "") -> bool:
    """True when `version` has the hole. `floats` is npm's ^ or ~, which can reach a fix alone."""
    have, fixes = _numbers(version), sorted(map(_numbers, fixed))
    if have >= fixes[-1]:
        return False
    # Two fixes in one major release, such as 1.56.3 and 1.57.1, mean every minor has its own.
    size = 1 if len({f[0] for f in fixes}) == len(fixes) else 2
    mine = [f for f in fixes if f[:size] == have[:size]]
    if any(have >= f for f in mine):
        return False
    if floats == "^":
        reach = 1 if have[0] else 2
        return not any(f[:reach] == have[:reach] for f in fixes)
    if floats == "~":
        return not any(f[:2] == have[:2] for f in fixes)
    return True


class AttackScanner(StaticScanner):
    """Code mistakes and old packages that make a well-known attack possible."""

    @property
    def name(self) -> str:
        return "argus-attacks"

    def _found(
        self, rule: Attack | Old, path: str, number: int, line: str, message: str
    ) -> StaticFinding:
        return StaticFinding(
            tool=self.name,
            rule_id=rule.rule_id,
            file_path=path,
            line_number=number,
            quoted_line=line.strip()[:240],
            severity=rule.severity,
            message=message,
            area=rule.area if isinstance(rule, Attack) else RiskArea.DEPS,
        )

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        lines = content.splitlines()
        found = self._old_packages(file_path, lines)
        if not file_path.lower().endswith(_PROSE):
            found += self._mistakes(file_path, content, lines)
        return found

    def _mistakes(self, path: str, content: str, lines: list[str]) -> list[StaticFinding]:
        lower = content.lower()
        rules = [
            (attack, find)
            for attack, files, find, needs, unless in _COMPILED
            if files.search(path)
            and any(h in lower for h in attack.hints)
            and (needs is None or needs.search(content))
            and (unless is None or not unless.search(content))
        ]
        if not rules:
            return []
        out: list[StaticFinding] = []
        flow = _Flow()
        web = bool(_FROM_REQUEST.search(content))  # Without a request there is nothing to follow.
        for number, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith((*_COMMENT, "--")):
                continue
            text = _statement(lines, number - 1)[:_JOIN_CHARS]
            shown = flow.read(text) if web else text
            seen: set[str] = set()
            for attack, find in rules:
                if attack.rule_id in seen:
                    continue
                match = find.search(shown)
                # Later lines get their own turn, so the problem has to start on this one.
                if match and match.start() < len(line) and not flow.was_checked(text):
                    seen.add(attack.rule_id)
                    out.append(self._found(attack, path, number, line, attack.message))
        return out

    def _old_packages(self, path: str, lines: list[str]) -> list[StaticFinding]:
        out: list[StaticFinding] = []

        def check(name: str, version: str, floats: str, number: int) -> None:
            old = OLD.get(re.sub(r"_", "-", name.lower()))
            if old and is_old(version, old.fixed, floats):
                shown = name.removeprefix("image:")
                fix = " or ".join(old.fixed)
                message = f"{shown} {version} has a known hole: {old.problem}. Fixed in {fix}."
                out.append(self._found(old, path, number, lines[number - 1], message))

        for files, pattern in _VERSIONS:
            if not files.search(path):
                continue
            image = "image:" if "FROM" in pattern.pattern else ""
            for number, line in enumerate(lines, start=1):
                if match := pattern.search(line[:500]):
                    name, *floats, version = match.groups()
                    check(image + name, version, "".join(floats), number)
        if _POM.search(path):
            name = ""
            for number, line in enumerate(lines, start=1):
                if match := _POM_NAME.search(line[:500]):
                    name = match.group(1)
                if (match := _POM_VERSION.search(line[:500])) and name:
                    check(name, match.group(1), "", number)
                    name = ""
        return out
