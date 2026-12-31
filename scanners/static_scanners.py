"""Static security scanners implementing `contracts.StaticScanner`."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from contracts.domain import RiskArea, Severity, StaticFinding
from contracts.errors import ScannerError
from contracts.interfaces import StaticScanner

# What a web request sends in: never safe to use as a path, an address or code.
_REQ = (
    r"(?:\brequest\.(?:args|form|values|json|GET|POST|params|query_params|get_json\()"
    r"|\breq(?:uest)?\.(?:query|params|body)\b|\breq\.(?:GET|POST)\b)"
)
# A SQL statement up to a place where a value goes, such as `SELECT .. FROM t WHERE id =`.
_VERB = r"\b(?:SELECT\s[^;]{1,200}?\sFROM|INSERT\s+INTO|UPDATE\s[^;]{1,80}?\sSET|DELETE\s+FROM)\b"
_VALUE = r"(?:=|<|>|\bLIKE|\bVALUES\s*\()\s*"


def _sql(inside: str) -> str:
    return rf"{inside}{{0,60}}?{_VERB}{inside}{{0,400}}?{_VALUE}"


_SQL_BUILT = "|".join(
    (
        # Python f-string, JavaScript template, C# and PHP interpolation
        r"\b(?:f|rf|fr)(\"\"\"|\"|')" + _sql(r"(?:(?!\1).)") + r"['\"%]{0,2}\{(?!\{)",
        r"(?<![\w.])`" + _sql(r"[^`]") + r"['\"%]{0,2}\$\{",
        r"\$\"" + _sql(r"[^\"]") + r"['%]{0,2}\{",
        r"\"" + _sql(r"[^\"]") + r"['%]{0,2}\{?\$[a-z_]",
        # "..." + name, and PHP's "..." . $name
        r"(\"|')" + _sql(r"(?:(?!\2).)") + r"['\"%]{0,2}\2\s*(?:\+|\.\s*\$)",
        # "...%s" % name, "...{}".format(name) and Go's Sprintf("...%s", name)
        r"(\"|')" + _sql(r"(?:(?!\3).)") + r"['\"]?(?:%s|\{\w{0,40}\})"
        r"(?:(?!\3).){0,200}\3\s*(?:%\s*[\w(]|\.format\()",
        r"Sprintf\(\s*[\"`]" + _sql(r"[^\"`]") + r"['%]{0,2}%[svq]",
    )
)

_CODE_PATTERNS: tuple[tuple[str, re.Pattern[str], Severity, RiskArea, str], ...] = (
    (
        "PY-SQLI",
        re.compile(
            r"\.execute(?:many|script)?\(\s*(?:[rR]?[fF][rR]?['\"]|(['\"])(?:(?!\1).)*\1\s*(?:%|\+|\.format\())"
        ),
        Severity.CRITICAL,
        RiskArea.INPUT,
        "SQL built from a string; pass values as query parameters instead.",
    ),
    (
        "PY-CMD",
        re.compile(
            r"subprocess\.(?:run|Popen|call|check_call|check_output)\(.{0,400}?shell\s*=\s*True"
        ),
        Severity.CRITICAL,
        RiskArea.INPUT,
        "Command injection risk: avoid shell=True in subprocess calls.",
    ),
    (
        "PY-EVAL",
        re.compile(r"(?<![\w.])eval\s*\("),
        Severity.CRITICAL,
        RiskArea.INPUT,
        "Unsafe eval() call can execute arbitrary code.",
    ),
    (
        "PY-YAML",
        re.compile(r"yaml\.load\((?!.*SafeLoader)"),
        Severity.CRITICAL,
        RiskArea.DESERIALIZATION,
        "Unsafe yaml.load(); use yaml.safe_load() instead.",
    ),
    (
        "PY-PICKLE",
        re.compile(r"\b(?:c?[pP]ickle|marshal|dill)\.loads?\("),
        Severity.CRITICAL,
        RiskArea.DESERIALIZATION,
        "Unsafe pickle deserialization on potentially untrusted data.",
    ),
    (
        "PY-MD5",
        re.compile(r"hashlib\.(?:md5|sha1)\((?!.*usedforsecurity\s*=\s*False)"),
        Severity.HIGH,
        RiskArea.CRYPTO,
        "Weak hash algorithm (MD5/SHA-1); use SHA-256 or Argon2.",
    ),
    (
        "TS-XSS",
        re.compile(
            r"\.insertAdjacentHTML\(|\.(?:inner|outer)HTML\s*\+?=(?!=)(?!\s*(['\"])[^'\"]*\1\s*;?\s*$)"
        ),
        Severity.HIGH,
        RiskArea.INPUT,
        "XSS risk: avoid putting untrusted strings into the page as HTML.",
    ),
    (
        "NET-TLS",
        re.compile(r"verify\s*=\s*False"),
        Severity.CRITICAL,
        RiskArea.NETWORK,
        "TLS certificate verification is disabled (verify=False).",
    ),
    (
        "TS-EXEC",
        re.compile(r"\bexec(?:Sync)?\(\s*(?:`|(['\"])(?:(?!\1).){0,300}\1\s*\+)"),
        Severity.CRITICAL,
        RiskArea.INPUT,
        "Command injection risk: text is joined into a command passed to exec().",
    ),
    (
        "PY-SYSTEM",
        re.compile(
            r"\bos\.(?:system|popen)\(\s*(?:[fF]['\"]|[^'\")]|['\"][^'\"]*['\"]\s*(?:%|\+|\.format))"
        ),
        Severity.CRITICAL,
        RiskArea.INPUT,
        "Command injection risk: use subprocess.run() with a list of arguments.",
    ),
    (
        "JWT-VERIFY",
        re.compile(r"['\"]?verify_(?:exp|signature|aud|iss)['\"]?\s*[:=]\s*(?:False|false)\b"),
        Severity.CRITICAL,
        RiskArea.AUTH,
        "A login token check is switched off, so expired or forged tokens are accepted.",
    ),
    (
        "JWT-NONE",
        re.compile(r"algorithms?['\"]?\s*[:=]\s*\[?\s*['\"]none['\"]", re.I),
        Severity.CRITICAL,
        RiskArea.AUTH,
        "The 'none' algorithm accepts login tokens without a signature.",
    ),
    (
        "TS-TLS",
        re.compile(
            r"rejectUnauthorized['\"]?\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED['\"\]]*\s*=\s*['\"]?0"
        ),
        Severity.CRITICAL,
        RiskArea.NETWORK,
        "TLS certificate verification is disabled.",
    ),
    (
        "TS-REACT-HTML",
        re.compile(r"dangerouslySetInnerHTML"),
        Severity.MEDIUM,
        RiskArea.INPUT,
        "XSS risk: make sure this HTML is sanitized before it is rendered.",
    ),
    (
        "PY-DEBUG",
        re.compile(r"\.run\([^)]{0,300}?\bdebug\s*=\s*True|^\s*DEBUG\s*=\s*True\b"),
        Severity.MEDIUM,
        RiskArea.CONFIG,
        "Debug mode shows internal errors to users; turn it off in production.",
    ),
    (
        "SQL-BUILT",
        re.compile(_SQL_BUILT, re.I),
        Severity.CRITICAL,
        RiskArea.INPUT,
        "A value is written straight into SQL; pass it as a query parameter instead.",
    ),
    (
        "USER-CODE",
        re.compile(r"(?<![\w.])(?:exec|eval|execSync|spawn|Function)\s*\([^)]{0,80}?" + _REQ),
        Severity.CRITICAL,
        RiskArea.INPUT,
        "Text from a web request is run as code or a command.",
    ),
    (
        "USER-PATH",
        re.compile(
            r"(?<!\w)(?:open|send_file|sendFile|readFile|readFileSync|createReadStream)\("
            r"(?![^\n]{0,200}(?:secure_filename|basename|safe_join))[^)]{0,120}?" + _REQ
        ),
        Severity.HIGH,
        RiskArea.INPUT,
        "A file path comes from a web request, so a visitor could read other files.",
    ),
    (
        "USER-URL",
        re.compile(
            r"(?:\b(?:requests|httpx|axios)\.(?:get|post|put|patch|head|delete)|\burlopen|(?<![\w.])fetch|\baxios)"
            r"\(\s*(?:url\s*=\s*)?" + _REQ
        ),
        Severity.HIGH,
        RiskArea.NETWORK,
        "The server opens an address from a web request; allow only addresses you trust.",
    ),
    (
        "USER-TEMPLATE",
        re.compile(r"\brender_template_string\(\s*(?:[fF]['\"]|" + _REQ + ")"),
        Severity.CRITICAL,
        RiskArea.INPUT,
        "Text from a user becomes a template, which can run code on the server.",
    ),
    (
        "USER-REDIRECT",
        re.compile(r"\bredirect\(\s*" + _REQ),
        Severity.MEDIUM,
        RiskArea.INPUT,
        "This sends visitors to an address taken from the request; check it first.",
    ),
    (
        "CORS-ANY",
        re.compile(
            r"origins?['\"]?\s*[:=]\s*\[?\s*['\"]\*['\"].{0,200}?credentials['\"]?\s*[:=]\s*true"
            r"|credentials['\"]?\s*[:=]\s*true.{0,200}?origins?['\"]?\s*[:=]\s*\[?\s*['\"]\*"
            r"|\borigin\s*:\s*true\b.{0,200}?credentials\s*:\s*true|\bcredentials\s*:\s*true\b.{0,200}?origin\s*:\s*true",
            re.I,
        ),
        Severity.HIGH,
        RiskArea.CONFIG,
        "Any website may call this with the visitor's login; list the sites you trust.",
    ),
    (
        "TLS-OFF",
        re.compile(
            r"\b_create_unverified_context\b|\bcheck_hostname\s*=\s*False|(?<![=!])=\s*ssl\.CERT_NONE"
            r"|\bInsecureSkipVerify\s*:\s*true|\bAutoAddPolicy\b|StrictHostKeyChecking[= ]no\b"
        ),
        Severity.HIGH,
        RiskArea.NETWORK,
        "The identity of the server is not checked.",
    ),
    (
        "WEAK-RANDOM",
        re.compile(
            r"(?:token|secret|password|passwd|otp|session_?id|api_?key|nonce|csrf|salt)\s*(?::\s*\w+\s*)?=(?!=)"
            r"[^=\n]{0,120}?(?:\brandom\.(?:choices?|randint|random|randrange|getrandbits|sample)\(|Math\.random\()",
            re.I,
        ),
        Severity.MEDIUM,
        RiskArea.CRYPTO,
        "These random values can be guessed; use `secrets` or `crypto` for tokens.",
    ),
    (
        "DYNAMIC-CODE",
        re.compile(r"(?<![\w.])exec\s*\(\s*(?!['\"`)\s])|\bnew\s+Function\((?!\s*\))"),
        Severity.MEDIUM,
        RiskArea.INPUT,
        "This runs text as code or a command; make sure no user can change it.",
    ),
    (
        "JS-WRITE",
        re.compile(r"\bdocument\.write(?:ln)?\(\s*(?!['\"][^'\"]*['\"]\s*\))"),
        Severity.MEDIUM,
        RiskArea.INPUT,
        "document.write can run scripts from untrusted text; set textContent instead.",
    ),
    (
        "PY-TAR",
        re.compile(r"\btar\w*(?:\.open\([^)]{0,200}\))?\.extractall\((?![^)]{0,200}\bfilter\s*=)"),
        Severity.MEDIUM,
        RiskArea.INPUT,
        "An archive can write outside this folder; add filter='data'.",
    ),
    (
        "PY-MKTEMP",
        re.compile(r"\btempfile\.mktemp\("),
        Severity.MEDIUM,
        RiskArea.CONFIG,
        "Another program can take this file name first; use tempfile.mkstemp().",
    ),
    (
        "OPEN-FILES",
        re.compile(r"\bchmod\([^)]{0,200}\b0?o?777\b(?!\s*[-&])|\bchmod\s+(?:-R\s+)?0?777\b"),
        Severity.MEDIUM,
        RiskArea.CONFIG,
        "Everyone on this computer can change this file.",
    ),
    (
        "PY-XXE",
        re.compile(r"\bresolve_entities\s*=\s*True"),
        Severity.MEDIUM,
        RiskArea.INPUT,
        "An XML file could read other files on this computer; use resolve_entities=False.",
    ),
    (
        "PLAIN-PASSWORD",
        re.compile(r"\.password\s*={2,3}\s*\w{0,40}password\b", re.I),
        Severity.MEDIUM,
        RiskArea.AUTH,
        "Passwords look compared as plain text; store a hash and verify that.",
    ),
    (
        "OPEN-COOKIE",
        re.compile(
            r"\.(?:cookie|set_cookie)\(\s*(?:key\s*=\s*)?['\"](?:sid|sess\w{0,30}|\w{0,30}token|auth\w{0,30}|jwt|connect\.sid)['\"]"
            r"(?!.{0,400}\bhttp_?only['\"]?\s*[:=]\s*true)",
            re.I,
        ),
        Severity.MEDIUM,
        RiskArea.AUTH,
        "Scripts on the page can read this login cookie; set HttpOnly and Secure.",
    ),
    (
        "NOSQL-USER",
        re.compile(
            r"\.(?:find|findOne|findOneAnd\w+|updateOne|updateMany|deleteOne|deleteMany)\(\s*\{(?!\s*where\b)"
            r"[^{}]{0,200}?(?::\s*|\.\.\.)" + _REQ
        ),
        Severity.MEDIUM,
        RiskArea.INPUT,
        "A visitor could send a query object here instead of text; turn it into a string first.",
    ),
    (
        "TIMING",
        re.compile(
            r"(?:\bhexdigest\(\)|\b\w{0,40}(?:digest|signature|hmac|api_?key))\s{0,4}[!=]={1,2}\s{0,4}"
            r"(?!(?:None|null|undefined|true|false|True|False)\b)[a-z][\w.]{0,60}(?![\w.(])"
            r"|\b[a-z][\w.]{0,60}\s{0,4}[!=]={1,2}\s*(?:\w{0,40}(?:hexdigest\(\)|_signature|_digest|_hmac)\b)"
        ),
        Severity.MEDIUM,
        RiskArea.CRYPTO,
        "Comparing secrets this way leaks timing; use hmac.compare_digest or timingSafeEqual.",
    ),
)

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str], Severity, str], ...] = (
    (
        "SECRET-AWS",
        re.compile(r"AKIA[0-9A-Z]{16}"),
        Severity.CRITICAL,
        "Hardcoded AWS access key detected.",
    ),
    (
        "SECRET-GH",
        re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
        Severity.CRITICAL,
        "Hardcoded GitHub token detected.",
    ),
    (
        "SECRET-OPENAI",
        re.compile(r"(?<![A-Za-z0-9])sk-(?=[A-Za-z\-_]{0,100}[0-9])[A-Za-z0-9\-_]{20,}"),
        Severity.CRITICAL,
        "Hardcoded OpenAI-style API key detected.",
    ),
    (
        "SECRET-GROQ",
        re.compile(r"gsk_[A-Za-z0-9]{20,}"),
        Severity.CRITICAL,
        "Hardcoded Groq API key detected.",
    ),
    (
        "SECRET-STRIPE",
        re.compile(r"\b[sr]k_live_[A-Za-z0-9]{16,}"),
        Severity.CRITICAL,
        "Hardcoded Stripe live key detected.",
    ),
    (
        "SECRET-SLACK",
        re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
        Severity.CRITICAL,
        "Hardcoded Slack token detected.",
    ),
    (
        "SECRET-GOOGLE",
        re.compile(r"\bAIza[0-9A-Za-z\-_]{35}"),
        Severity.CRITICAL,
        "Hardcoded Google API key detected.",
    ),
    # Only literal values on sensitive names; obvious placeholders and lookups are left alone.
    (
        "SECRET-PASSWORD",
        re.compile(
            r"(?i)(?:password|passwd|secret(?:_?key)?|api_?key|auth_?token|access_?token|sign(?:ing)?_?key|encryption_?key|jwt_?key)['\"]?\s*(?::\s*str\s*)?[:=]\s*"
            r"(['\"])(?![^'\"]*(?:your|example|placeholder|changeme|change-me|redacted|dummy|\$\{|\{\{|<|\*\*\*|\s))"
            r"(?=[^'\"]*[0-9!@#$%^&*])[^'\"]{8,}\1"
        ),
        Severity.CRITICAL,
        "Password or key written directly in the code.",
    ),
    (
        "SECRET-DEFAULT",
        re.compile(
            r"(?:\benviron\.get|\bgetenv)\(\s*['\"]\w{0,40}(?:SECRET|PASSWORD|TOKEN|_KEY)\w{0,40}['\"]\s*,\s*['\"][^'\"]{6,}['\"]"
            r"|\bprocess\.env\.\w{0,40}(?:SECRET|PASSWORD|TOKEN|_KEY)\w{0,40}\s*(?:\|\||\?\?)\s*['\"][^'\"]{6,}['\"]"
        ),
        Severity.MEDIUM,
        "If this setting is missing, a secret everyone can read is used; stop with an error instead.",
    ),
    (
        "SECRET-URL",
        re.compile(
            r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb|rediss?|amqps?|mssql)(?:\+\w{1,20})?://[^\s:/@'\"]{0,64}:"
            r"(?!(?:password|passwd|pass|secret|postgres|example|changeme|your|xxx|\*\*\*)[^@]{0,20}@)"
            r"[^\s@'\"${<%]{6,128}@(?!127\.|0\.0\.0\.0|[\w.-]{0,80}example\.)[\w-]{1,80}\."
        ),
        Severity.CRITICAL,
        "Database address with its password in it.",
    ),
    (
        "SECRET-JWT",
        re.compile(r"\beyJ[\w-]{10,2000}\.eyJ[\w-]{10,2000}\.[\w-]{10,}"),
        Severity.MEDIUM,
        "Login token in the code; make sure it is meant to be public.",
    ),
    (
        "SECRET-PEM",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
        Severity.CRITICAL,
        "Embedded private key detected.",
    ),
)


# Text that only talks about code. Secrets are still looked for in these.
_PROSE = (".md", ".markdown", ".rst", ".txt", ".adoc")
_COMMENT = ("#", "//", "/*", "* ", "<!--")
_JOIN_LINES, _JOIN_CHARS = 15, 2_000


def _statement(lines: list[str], start: int) -> str:
    """The line at `start`, plus the lines after it while a list, bracket or long string goes on."""
    text = lines[start]
    for line in lines[start + 1 : start + _JOIN_LINES]:
        if len(text) > _JOIN_CHARS or not (
            sum(map(text.count, "([{")) > sum(map(text.count, ")]}"))
            or text.count('"""') % 2
            or text.count("`") % 2
            or text.rstrip().endswith(",")
        ):
            break
        if not line.lstrip().startswith(_COMMENT):
            text += " " + line.strip()[:_JOIN_CHARS]
    return text


# Just enough memory to follow a value from a web request through a variable.
_ASSIGN = re.compile(
    r"^\s*(?:(?:const|let|var)\s+)?([A-Za-z_]\w*)\s*(?::[^=]{1,60})?=(?![=>])\s*(.+)"
)
_FROM_REQUEST = re.compile(_REQ)
_REQUEST_FIELD = re.compile(r"\breq(?:uest)?\.\w+\.\w+")
_MADE_SAFE = re.compile(
    r"secure_filename|basename|safe_join|encodeURIComponent|parseInt|\bNumber\(|\bint\(|\bUUID\(|sanitiz|DOMPurify"
    r"|escape|valid|allow|starts_?with|quote\(|\.parse\(",
    re.I,
)
_CHECKED = re.compile(r"\b(?:if|elif|assert|unless|while)\b.*(?:\(|[!=]=|\bin\b)|valid|allow", re.I)
_FOLLOWED = {"USER-CODE", "USER-PATH", "USER-URL", "USER-TEMPLATE", "USER-REDIRECT", "NOSQL-USER"}
_HTML_RULES = {"TS-REACT-HTML", "TS-XSS"}
_FUNCTION = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:def|function)\s+(\w+)|^\s*(?:export\s+)?const\s+(\w+)\s*=.*=>"
)
_SECRET_NAME = re.compile(
    r"token|secret|password|passwd|otp|nonce|csrf|api_?key|session_?id|(?:reset|verif\w*|invite|login|auth)_?code",
    re.I,
)
_RANDOM = re.compile(
    r"\brandom\.(?:choices?|randint|random|randrange|getrandbits|sample)\(|\bMath\.random\("
)


class _Flow:
    """Remembers which variables in this change came from a web request or were cleaned."""

    def __init__(self) -> None:
        self.unsafe: set[str] = set()
        self.clean: set[str] = set()
        self.function = ""
        self.checked: set[str] = set()  # Such as `req.body.email`, once an `if` has looked at it.

    def read(self, text: str) -> str:
        """Learn from a statement. Returns it with the request put back where a variable hides it."""
        if len(text) > _JOIN_CHARS:
            return text  # Generated or packed code. Following it would take too long.
        if match := _FUNCTION.search(text):
            self.function = match.group(1) or match.group(2)
            self.unsafe, self.clean, self.checked = set(), set(), set()
        shown = text
        for name in self.unsafe:
            shown = re.sub(rf"(?<![\w.'\"]){name}\b(?!\s*[=:'\"])", f"request.args[{name}]", shown)
        if match := _ASSIGN.match(text):
            name, value = match.groups()
            self.unsafe.discard(name)
            self.clean.discard(name)
            if _MADE_SAFE.search(value):
                self.clean.add(name)
            elif len(self.unsafe) < 50 and (
                _FROM_REQUEST.search(value)
                or any(re.search(rf"(?<![\w.]){v}\b", value) for v in self.unsafe)
            ):
                self.unsafe.add(name)
        elif _CHECKED.search(text):
            self.checked.update(_REQUEST_FIELD.findall(text)[:20])
            self.unsafe = {v for v in self.unsafe if not re.search(rf"\b{v}\b", text)}
        return shown

    def was_checked(self, text: str) -> bool:
        return any(field in text for field in self.checked)

    def cleaned(self, text: str) -> bool:
        return bool(_MADE_SAFE.search(text)) or any(
            re.search(rf"\b{name}\b", text) for name in self.clean
        )


class BuiltinPatternScanner(StaticScanner):
    """Checks one statement at a time, even when it is spread over several lines."""

    @property
    def name(self) -> str:
        return "argus-pattern"

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        findings: list[StaticFinding] = []
        if file_path.lower().endswith(_PROSE):
            return findings
        lines = content.splitlines()
        flow = _Flow()
        for lineno, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith(_COMMENT):
                continue
            text = _statement(lines, lineno - 1)
            shown = flow.read(text)
            sql_found = False
            for rule_id, pattern, severity, area, message in _CODE_PATTERNS:
                if rule_id == "SQL-BUILT" and sql_found:
                    continue  # Already reported by PY-SQLI.
                # Later lines get their own turn, so the problem has to start on this one.
                match = pattern.search(shown if rule_id in _FOLLOWED else text)
                if rule_id == "WEAK-RANDOM" and not match and _SECRET_NAME.search(flow.function):
                    match = _RANDOM.search(text)
                if rule_id in _FOLLOWED and flow.was_checked(text):
                    continue
                if match and rule_id in _HTML_RULES and flow.cleaned(text):
                    continue
                if match and match.start() < len(line):
                    sql_found = sql_found or rule_id == "PY-SQLI"
                    findings.append(
                        StaticFinding(
                            tool=self.name,
                            rule_id=rule_id,
                            file_path=file_path,
                            line_number=lineno,
                            quoted_line=stripped[:240],
                            severity=severity,
                            message=message,
                            area=area,
                        )
                    )
        return findings


class BuiltinSecretScanner(StaticScanner):
    """Zero-dependency secret scanner mirroring core Gitleaks patterns."""

    @property
    def name(self) -> str:
        return "argus-secrets"

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        findings: list[StaticFinding] = []
        for lineno, line in enumerate(content.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            for rule_id, pattern, severity, message in _SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(
                        StaticFinding(
                            tool=self.name,
                            rule_id=rule_id,
                            file_path=file_path,
                            line_number=lineno,
                            quoted_line=stripped[:240],
                            severity=severity,
                            message=message,
                            area=RiskArea.SECRETS,
                        )
                    )
        return findings


class SemgrepAdapter(StaticScanner):
    """CLI adapter for Semgrep with graceful fallback to BuiltinPatternScanner."""

    def __init__(self, *, fallback_to_builtin: bool = True) -> None:
        self._fallback = BuiltinPatternScanner() if fallback_to_builtin else None

    @property
    def name(self) -> str:
        return "semgrep"

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        exe = shutil.which("semgrep")
        if exe is None:
            if self._fallback is not None:
                return self._fallback.scan(file_path, content)
            raise ScannerError("semgrep binary not found on PATH")
        suffix = Path(file_path).suffix or ".py"
        with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8") as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        try:
            proc = subprocess.run(
                [exe, "--json", "--quiet", "--config", "auto", str(tmp_path)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            data = json.loads(proc.stdout or "{}")
            lines = content.splitlines()
            out: list[StaticFinding] = []
            for item in data.get("results", []):
                ln = int(item.get("start", {}).get("line", 1))
                qline = lines[ln - 1].strip() if 0 < ln <= len(lines) else file_path
                out.append(
                    StaticFinding(
                        tool=self.name,
                        rule_id=str(item.get("check_id", "semgrep-rule"))[:128],
                        file_path=file_path,
                        line_number=ln,
                        quoted_line=qline[:240],
                        severity=Severity.HIGH,
                        message=str(item.get("extra", {}).get("message", "Semgrep finding"))[:500],
                    )
                )
            return out
        except Exception as exc:
            if self._fallback is not None:
                return self._fallback.scan(file_path, content)
            raise ScannerError(f"Semgrep scan failed: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)


class GitleaksAdapter(StaticScanner):
    """CLI adapter for Gitleaks with graceful fallback to BuiltinSecretScanner."""

    def __init__(self, *, fallback_to_builtin: bool = True) -> None:
        self._fallback = BuiltinSecretScanner() if fallback_to_builtin else None

    @property
    def name(self) -> str:
        return "gitleaks"

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        exe = shutil.which("gitleaks")
        if exe is None:
            if self._fallback is not None:
                return self._fallback.scan(file_path, content)
            raise ScannerError("gitleaks binary not found on PATH")
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / Path(file_path).name
            target.write_text(content, encoding="utf-8")
            report = Path(tmpdir) / "report.json"
            try:
                subprocess.run(
                    [exe, "detect", "--no-git", "--source", tmpdir, "--report-path", str(report)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if not report.exists():
                    return []
                items = json.loads(report.read_text(encoding="utf-8") or "[]")
                return [
                    StaticFinding(
                        tool=self.name,
                        rule_id=str(it.get("RuleID", "gitleaks"))[:128],
                        file_path=file_path,
                        line_number=max(1, int(it.get("StartLine", 1))),
                        quoted_line=str(it.get("Match", "redacted"))[:240],
                        severity=Severity.CRITICAL,
                        message="Secret detected by Gitleaks.",
                        area=RiskArea.SECRETS,
                    )
                    for it in items
                ]
            except Exception as exc:
                if self._fallback is not None:
                    return self._fallback.scan(file_path, content)
                raise ScannerError(f"Gitleaks scan failed: {exc}") from exc


def default_scanners() -> list[StaticScanner]:
    from scanners.attacks import AttackScanner  # It builds on this file.

    return [BuiltinPatternScanner(), BuiltinSecretScanner(), AttackScanner()]
