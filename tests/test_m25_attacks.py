"""Milestone 25: the mistakes behind well-known attacks, each with a safe version to leave alone."""

from __future__ import annotations

import time

import pytest

from argus.service import ArgusService
from contracts.domain import Severity
from contracts.tools import VerifyChangeInput
from scanners import AttackScanner, default_scanners
from scanners.attacks import is_old

# (attack, file, unsafe code, rule that must fire)
UNSAFE = [
    ("http/2 rapid reset", "go.mod", "require golang.org/x/net v0.16.0", "HTTP2-RESET"),
    ("http/2 rapid reset", "Dockerfile", "FROM node:18.18.1-alpine", "HTTP2-RESET"),
    (
        "http/2 rapid reset",
        "pom.xml",
        "<artifactId>netty-codec-http2</artifactId>\n<version>4.1.99.Final</version>",
        "HTTP2-RESET",
    ),
    (
        "http/2 rapid reset",
        "deploy/nginx.conf",
        "http2_max_concurrent_streams 10000;",
        "HTTP2-RESET",
    ),
    (
        "52-character username",
        "a.py",
        "key = bcrypt.hashpw((user_id + username + password).encode(), salt)",
        "BCRYPT-LONG",
    ),
    (
        "52-character username",
        "a.ts",
        "const h = await bcrypt.hash(`${id}${username}${password}`, 10)",
        "BCRYPT-LONG",
    ),
    (
        "52-character username",
        "a.py",
        'bcrypt.checkpw(f"{username}{password}".encode(), h)',
        "BCRYPT-LONG",
    ),
    ("forged SAML", "a.ts", "new SamlStrategy({ wantAssertionsSigned: false })", "SAML-UNSIGNED"),
    (
        "forged SAML",
        "saml/settings.json",
        '{"security": {"wantAssertionsSigned": false}}',
        "SAML-UNSIGNED",
    ),
    (
        "forged SAML",
        "a.py",
        'xml = base64.b64decode(request.form["SAMLResponse"])',
        "SAML-UNSIGNED",
    ),
    ("forged SAML", "package.json", '  "samlify": "2.9.0",', "SAML-UNSIGNED"),
    (
        "Microsoft email",
        "a.ts",
        'const url = "https://login.microsoftonline.com"\nconst u = await db.user.findUnique({ where: { email: claims.email } })',
        "MS-EMAIL-LOGIN",
    ),
    (
        "Microsoft email",
        "a.py",
        'import msal\nuser = User.objects.get(email=claims["preferred_username"])',
        "MS-EMAIL-LOGIN",
    ),
    (
        "Microsoft email",
        "a.ts",
        "AzureAD({ allowDangerousEmailAccountLinking: true })",
        "EMAIL-LINKING",
    ),
    (
        "GraphQL aliases",
        "a.ts",
        "const server = new ApolloServer({ typeDefs, resolvers })",
        "GRAPHQL-ALIAS",
    ),
    ("GraphQL aliases", "a.py", "schema = strawberry.Schema(query=Query)", "GRAPHQL-ALIAS"),
    (
        "replayed 2FA code",
        "a.py",
        "if pyotp.TOTP(user.key).verify(code):\n    login(user)",
        "OTP-REPLAY",
    ),
    (
        "replayed 2FA code",
        "a.ts",
        "const ok = speakeasy.totp.verify({ secret, token })",
        "OTP-REPLAY",
    ),
    ("replayed 2FA code", "a.ts", "if (authenticator.check(code, secret)) login()", "OTP-REPLAY"),
    ("frozen by a regex", "a.py", 're.match(r"^(\\w+\\s?)*$", text)', "REGEX-FREEZE"),
    ("frozen by a regex", "a.ts", "const ok = /^([a-zA-Z0-9]+)*$/.test(name)", "REGEX-FREEZE"),
    ("frozen by a regex", "A.java", 'Pattern.compile("(a+)+$")', "REGEX-FREEZE"),
    ("frozen by a regex", "a.ts", "const rx = new RegExp(req.query.q)", "REGEX-FREEZE"),
    (
        "JWT with the public key",
        "a.py",
        'jwt.decode(t, key, algorithms=["RS256", "HS256"])',
        "JWT-KEY-MIX",
    ),
    ("JWT with the public key", "a.ts", "jwt.verify(token, publicKey)", "JWT-KEY-MIX"),
    (
        "JWT with the public key",
        "a.py",
        'jwt.decode(t, key, algorithms=[jwt.get_unverified_header(t)["alg"]])',
        "JWT-KEY-MIX",
    ),
    ("JWT with the public key", "requirements.txt", "python-jose==3.3.0", "JWT-KEY-MIX"),
    (
        "request smuggling",
        "a.ts",
        "http.createServer({ insecureHTTPParser: true }, app)",
        "HTTP-SMUGGLE",
    ),
    ("request smuggling", "requirements.txt", "gunicorn==21.2.0", "HTTP-SMUGGLE"),
    ("request smuggling", "haproxy.conf", "option accept-invalid-http-request", "HTTP-SMUGGLE"),
    (
        "poisoned cache",
        "a.ts",
        'const host = req.headers["x-forwarded-host"]',
        "HOST-TRUST",
    ),
    (
        "poisoned cache",
        "a.py",
        "link = f\"https://{request.headers.get('Host')}/reset/{token}\"",
        "HOST-TRUST",
    ),
    ("poisoned cache", "settings.py", "USE_X_FORWARDED_HOST = True", "HOST-TRUST"),
    (
        "past the rate limit",
        "a.py",
        'ip = request.headers.get("X-Forwarded-For", "")',
        "FAKE-IP",
    ),
    ("past the rate limit", "a.ts", 'app.set("trust proxy", true)', "FAKE-IP"),
    (
        "past RLS with a view",
        "migrations/2.sql",
        "alter table notes enable row level security;\ncreate view all_notes as select * from notes;",
        "RLS-VIEW",
    ),
    (
        "guessed Math.random token",
        "a.ts",
        "const resetToken = Math.random().toString(36)",
        "WEAK-RANDOM",
    ),
    (
        "guessed by timing",
        "a.ts",
        'if (req.headers["x-api-key"] === process.env.API_KEY) next()',
        "TIMING-ENV",
    ),
    ("guessed by timing", "a.py", "if token != settings.WEBHOOK_SECRET:", "TIMING-ENV"),
    (
        "padding oracle",
        "a.py",
        "cipher = Cipher(algorithms.AES(key), modes.CBC(iv))",
        "CBC-ORACLE",
    ),
    (
        "padding oracle",
        "a.ts",
        'const d = crypto.createDecipheriv("aes-256-cbc", key, iv)',
        "CBC-ORACLE",
    ),
    ("padding oracle", "a.py", "AES.new(key, AES.MODE_ECB)", "ECB-MODE"),
    ("prototype pollution", "a.ts", "_.merge(settings, req.body)", "PROTO-POLLUTE"),
    (
        "prototype pollution",
        "a.js",
        "const patch = req.body\nconst next = _.defaultsDeep({}, patch, base)",
        "PROTO-POLLUTE",
    ),
    (
        "prototype pollution",
        "a.js",
        "for (const k in src) {\n  dst[k] = deepMerge(dst[k], src[k])\n}",
        "PROTO-POLLUTE",
    ),
    ("code in a template", "a.py", 'Template(request.form["t"]).render()', "TEMPLATE-CODE"),
    ("code in a template", "a.ts", "res.send(ejs.render(req.body.tpl))", "TEMPLATE-CODE"),
    (
        "code in a template",
        "a.py",
        'src = request.args["t"]\nout = env.from_string(src).render()',
        "TEMPLATE-CODE",
    ),
    ("XXE", "a.ts", "libxml.parseXml(body, { noent: true })", "XXE"),
    ("XXE", "a.php", "$d->loadXML($x, LIBXML_NOENT);", "XXE"),
    ("XXE", "A.java", "var f = DocumentBuilderFactory.newInstance();", "XXE"),
    ("WebSocket hijack", "a.ts", "const wss = new WebSocketServer({ server })", "WS-ORIGIN"),
    (
        "WebSocket hijack",
        "a.go",
        "CheckOrigin: func(r *http.Request) bool { return true },",
        "WS-ORIGIN",
    ),
    ("WebSocket hijack", "a.py", '@app.websocket("/ws")\nasync def ws(s): ...', "WS-ORIGIN"),
    ("copied username", "a.py", "username = form.username.strip().lower()", "NAME-TWIN"),
    ("copied username", "a.ts", "const userName = body.username.toLowerCase()", "NAME-TWIN"),
]
SAFE = [
    ("go.mod", "require golang.org/x/net v0.17.0"),
    ("go.mod", "require google.golang.org/grpc v1.57.1"),
    ("Dockerfile", "FROM node:22-alpine"),
    ("Dockerfile", "FROM node:20.11.0"),
    ("nginx.conf", "http2_max_concurrent_streams 128;\nkeepalive_requests 1000;"),
    ("a.py", "h = bcrypt.hashpw(password.encode(), bcrypt.gensalt())"),
    ("a.ts", "const h = await bcrypt.hash(password, SALT_ROUNDS + 2)"),
    ("a.ts", "new SamlStrategy({ wantAssertionsSigned: true })"),
    ("a.ts", "saml({ wantAssertionsSigned: false, wantAuthnResponseSigned: true })"),
    ("package.json", '  "samlify": "^2.10.0",'),
    ("package.json", '  "lodash": "^4.17.20",'),
    (
        "a.ts",
        "// login.microsoftonline.com\ndb.user.findUnique({ where: { oid: claims.oid, tid: claims.tid } })",
    ),
    ("a.ts", "db.user.findUnique({ where: { email: profile.email } })"),
    ("a.ts", "new ApolloServer({ schema, validationRules: [maxAliases(5)] })"),
    (
        "a.py",
        "step = totp.timecode(now)\nif step <= user.last_step: abort(401)\nok = totp.verify(code)",
    ),
    ("a.py", 're.match(r"^\\w+(?:-\\w+)*$", text)'),
    ("a.py", 're.compile(r"(?:\\w+,)*\\w+")'),
    ("a.ts", "const ok = /^[a-z]+$/.test(name)"),
    ("a.ts", "const half = (total / 2) * (rate + 1) / 3"),
    ("a.py", 'jwt.decode(t, key, algorithms=["RS256"])'),
    ("a.py", 'jwt.decode(t, key, algorithms=["HS256", "HS512"])'),
    ("a.ts", 'jwt.verify(token, publicKey, { algorithms: ["RS256"] })'),
    ("a.ts", "jwt.verify(token, process.env.JWT_SECRET)"),
    ("requirements.txt", "gunicorn>=20\nh11==0.16.0\nrequests==2.0.0"),
    ("a.ts", "http.createServer(app)"),
    ("a.py", 'link = f"{settings.SITE_URL}/reset/{token}"'),
    ("a.py", "ip = request.client.host"),
    ("a.ts", 'app.set("trust proxy", 1)'),
    (
        "a.sql",
        "alter table notes enable row level security;\ncreate view mine with (security_invoker = true) as select * from notes;",
    ),
    ("a.sql", "create view totals as select sum(x) from sales;"),
    ("a.ts", "if (process.env.API_KEY === undefined) throw new Error()"),
    ("a.py", "if settings.SECRET_KEY == None:"),
    ("a.py", "AESGCM(key).encrypt(nonce, data, None)"),
    ("a.py", "tag = hmac.new(k, c, sha256).digest()\nCipher(algorithms.AES(key), modes.CBC(iv))"),
    ("a.ts", "_.merge(defaults, options)"),
    ("a.ts", 'if (k === "__proto__") continue\ndst[k] = merge(dst[k], src[k])'),
    ("a.py", 'Template("Hello {{ name }}").render(name=request.args["n"])'),
    ("a.ts", 'res.render("home", { name: req.query.name })'),
    (
        "A.java",
        'f = DocumentBuilderFactory.newInstance();\nf.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);',
    ),
    ("a.ts", "new WebSocketServer({ verifyClient: (i) => allowed.has(i.origin) })"),
    ("a.ts", 'const socket = new WebSocket("wss://api.example.com")'),
    ("a.py", 'username = unicodedata.normalize("NFKC", form.username).lower()'),
    ("a.py", "email = form.email.lower()"),
    ("README.md", "Never use new ApolloServer({ typeDefs }) without limits."),
]


def rules(path: str, code: str) -> list[str]:
    return [f.rule_id for s in default_scanners() for f in s.scan(path, code)]


@pytest.mark.parametrize(("attack", "path", "code", "rule"), UNSAFE)
def test_each_attack_is_caught(attack: str, path: str, code: str, rule: str) -> None:
    assert rule in rules(path, code), attack


@pytest.mark.parametrize(("path", "code"), SAFE)
def test_the_safe_way_is_left_alone(path: str, code: str) -> None:
    assert AttackScanner().scan(path, code) == []


@pytest.mark.parametrize(
    ("version", "fixed", "floats", "old"),
    [
        ("1.55.0", ("1.56.3", "1.57.1", "1.58.3"), "", True),
        ("1.56.3", ("1.56.3", "1.57.1", "1.58.3"), "", False),
        ("1.57.0", ("1.56.3", "1.57.1", "1.58.3"), "", True),
        ("1.60.0", ("1.56.3", "1.57.1", "1.58.3"), "", False),
        ("19.0.0", ("18.18.2", "20.8.1"), "", True),
        ("4.0.0", ("2.1.6", "3.2.1", "6.0.1"), "^", True),
        ("3.0.0", ("2.1.6", "3.2.1", "6.0.1"), "^", False),
        ("4.17.20", ("4.17.23",), "~", False),
        ("4.16.0", ("4.17.23",), "~", True),
        ("0.14", ("0.16.0",), "", True),
    ],
)
def test_versions_are_compared_per_branch(
    version: str, fixed: tuple[str, ...], floats: str, old: bool
) -> None:
    assert is_old(version, fixed, floats) is old


def test_only_code_that_is_wrong_by_itself_blocks_a_commit() -> None:
    """A diff can hide the line that makes it safe, so a missing guard is a warning."""

    def worst(path: str, code: str) -> set[Severity]:
        return {f.severity for f in AttackScanner().scan(path, code)}

    assert worst("a.ts", "new WebSocketServer({ server })") == {Severity.MEDIUM}
    assert worst("a.ts", "new ApolloServer({ schema })") == {Severity.MEDIUM}
    assert worst("a.py", 'jwt.decode(t, k, algorithms=["RS256", "HS256"])') == {Severity.HIGH}


def test_a_commit_with_a_forged_token_hole_is_blocked() -> None:
    line = 'claims = jwt.decode(t, key, algorithms=["RS256", "HS256"])'
    diff = (
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -9,0 +10,2 @@\n"
        f"+import jwt\n+{line}\n"
    )
    ask = VerifyChangeInput.model_validate({"repo": "shop", "diff": diff, "change_id": "1"})
    result = ArgusService(ai=False).check("test", ask)
    assert [(f.rule_id, f.line_number) for f in result["findings"]] == [("JWT-KEY-MIX", 11)]


@pytest.mark.parametrize(
    "piece",
    [
        "re.compile('(a+",
        "x = /(\\w+",
        "bcrypt.hash(`${",
        "algorithms=['RS256',",
        "username = username",
        "dst[k] = merge(",
        "_.merge(a, (,\n",
        "transfer-encoding: 'content-length',\n",
        "create view x ",
        "new WebSocketServer({\n",
    ],
)
def test_hostile_text_cannot_freeze_the_new_checks(piece: str) -> None:
    for name in ("a.ts", "a.py", "a.sql"):
        started = time.perf_counter()
        AttackScanner().scan(name, piece * (100_000 // len(piece)))
        assert time.perf_counter() - started < 10
