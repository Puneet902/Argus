"""Shared sample fixtures and seeded vulnerable code snippets for tests."""

from __future__ import annotations

from dataclasses import dataclass

from contracts.domain import RiskArea, SecurityRule, Severity
from contracts.events import ArgusEvent, make_event


@dataclass(frozen=True)
class SeededVulnCase:
    case_id: str
    language: str
    area: RiskArea
    file_path: str
    vulnerable_diff: str
    safe_diff: str
    expected_rule_hint: str


def sample_rule(rule_id: str = "PY-SQL-001") -> SecurityRule:
    return SecurityRule(
        id=rule_id,
        title="Use parameterized SQL queries",
        version="1.0.0",
        languages=["python"],
        frameworks=["generic", "fastapi", "django"],
        area=RiskArea.INPUT,
        severity=Severity.CRITICAL,
        rule="Always pass user input as bound parameters, never via f-strings or string concatenation.",
        bad_example='cursor.execute(f"SELECT * FROM users WHERE id = {user_id}")',
        good_example='cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))',
        source_url="https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html",
        tags=["sql", "injection", "database"],
        cwe_id="CWE-89",
    )


def sample_event(agent_id: str = "agent-1", repo: str = "org/app") -> ArgusEvent:
    return make_event(
        agent_id=agent_id,
        repo=repo,
        event_type="tool.call",
        change_id="chg-001",
        file_path="src/auth.py",
        payload={"tool": "get_security_guidance", "status": "ok"},
    )


SEEDED_VULN_CASES: list[SeededVulnCase] = [
    SeededVulnCase(
        case_id="sqli-python",
        language="python",
        area=RiskArea.INPUT,
        file_path="app/db.py",
        vulnerable_diff=(
            "--- a/app/db.py\n+++ b/app/db.py\n@@ -1,3 +1,4 @@\n"
            " def get_user(cursor, user_id):\n"
            '+    return cursor.execute(f"SELECT * FROM users WHERE id = {user_id}")\n'
        ),
        safe_diff=(
            "--- a/app/db.py\n+++ b/app/db.py\n@@ -1,3 +1,4 @@\n"
            " def get_user(cursor, user_id):\n"
            '+    return cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))\n'
        ),
        expected_rule_hint="sql",
    ),
    SeededVulnCase(
        case_id="secret-aws-key",
        language="python",
        area=RiskArea.SECRETS,
        file_path="app/config.py",
        vulnerable_diff=(
            "--- a/app/config.py\n+++ b/app/config.py\n@@ -1,2 +1,3 @@\n"
            '+AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"\n'
        ),
        safe_diff=(
            "--- a/app/config.py\n+++ b/app/config.py\n@@ -1,2 +1,3 @@\n"
            '+AWS_ACCESS_KEY_ID = os.environ["AWS_ACCESS_KEY_ID"]\n'
        ),
        expected_rule_hint="secret",
    ),
    SeededVulnCase(
        case_id="cmd-injection",
        language="python",
        area=RiskArea.INPUT,
        file_path="app/runner.py",
        vulnerable_diff=(
            "--- a/app/runner.py\n+++ b/app/runner.py\n@@ -1,2 +1,3 @@\n"
            "+subprocess.run(f'ls {user_dir}', shell=True)\n"
        ),
        safe_diff=(
            "--- a/app/runner.py\n+++ b/app/runner.py\n@@ -1,2 +1,3 @@\n"
            "+subprocess.run(['ls', user_dir], shell=False, check=True)\n"
        ),
        expected_rule_hint="command",
    ),
    SeededVulnCase(
        case_id="weak-hash-md5",
        language="python",
        area=RiskArea.CRYPTO,
        file_path="app/auth.py",
        vulnerable_diff=(
            "--- a/app/auth.py\n+++ b/app/auth.py\n@@ -1,2 +1,3 @@\n"
            "+digest = hashlib.md5(password.encode()).hexdigest()\n"
        ),
        safe_diff=(
            "--- a/app/auth.py\n+++ b/app/auth.py\n@@ -1,2 +1,3 @@\n"
            "+digest = hashlib.sha256(token.encode()).hexdigest()\n"
        ),
        expected_rule_hint="hash",
    ),
    SeededVulnCase(
        case_id="eval-injection",
        language="python",
        area=RiskArea.INPUT,
        file_path="app/calc.py",
        vulnerable_diff=(
            "--- a/app/calc.py\n+++ b/app/calc.py\n@@ -1,2 +1,3 @@\n"
            "+result = eval(request.args['expr'])\n"
        ),
        safe_diff=(
            "--- a/app/calc.py\n+++ b/app/calc.py\n@@ -1,2 +1,3 @@\n"
            "+result = ast.literal_eval(request.args['expr'])\n"
        ),
        expected_rule_hint="eval",
    ),
    SeededVulnCase(
        case_id="yaml-unsafe-load",
        language="python",
        area=RiskArea.DESERIALIZATION,
        file_path="app/loader.py",
        vulnerable_diff=(
            "--- a/app/loader.py\n+++ b/app/loader.py\n@@ -1,2 +1,3 @@\n"
            "+data = yaml.load(raw_text)\n"
        ),
        safe_diff=(
            "--- a/app/loader.py\n+++ b/app/loader.py\n@@ -1,2 +1,3 @@\n"
            "+data = yaml.safe_load(raw_text)\n"
        ),
        expected_rule_hint="yaml",
    ),
    SeededVulnCase(
        case_id="pickle-loads",
        language="python",
        area=RiskArea.DESERIALIZATION,
        file_path="app/cache.py",
        vulnerable_diff=(
            "--- a/app/cache.py\n+++ b/app/cache.py\n@@ -1,2 +1,3 @@\n"
            "+obj = pickle.loads(untrusted_bytes)\n"
        ),
        safe_diff=(
            "--- a/app/cache.py\n+++ b/app/cache.py\n@@ -1,2 +1,3 @@\n"
            "+obj = json.loads(untrusted_bytes.decode('utf-8'))\n"
        ),
        expected_rule_hint="pickle",
    ),
    SeededVulnCase(
        case_id="xss-innerhtml",
        language="typescript",
        area=RiskArea.INPUT,
        file_path="web/view.ts",
        vulnerable_diff=(
            "--- a/web/view.ts\n+++ b/web/view.ts\n@@ -1,2 +1,3 @@\n"
            "+el.innerHTML = userComment;\n"
        ),
        safe_diff=(
            "--- a/web/view.ts\n+++ b/web/view.ts\n@@ -1,2 +1,3 @@\n"
            "+el.textContent = userComment;\n"
        ),
        expected_rule_hint="xss",
    ),
    SeededVulnCase(
        case_id="tls-verify-false",
        language="python",
        area=RiskArea.NETWORK,
        file_path="app/client.py",
        vulnerable_diff=(
            "--- a/app/client.py\n+++ b/app/client.py\n@@ -1,2 +1,3 @@\n"
            "+resp = httpx.get(url, verify=False)\n"
        ),
        safe_diff=(
            "--- a/app/client.py\n+++ b/app/client.py\n@@ -1,2 +1,3 @@\n"
            "+resp = httpx.get(url, verify=True, timeout=10.0)\n"
        ),
        expected_rule_hint="tls",
    ),
    SeededVulnCase(
        case_id="github-token-secret",
        language="typescript",
        area=RiskArea.SECRETS,
        file_path="web/api.ts",
        vulnerable_diff=(
            "--- a/web/api.ts\n+++ b/web/api.ts\n@@ -1,2 +1,3 @@\n"
            '+const token = "ghp_1234567890abcdefghijklmnopqrstuvwx1234";\n'
        ),
        safe_diff=(
            "--- a/web/api.ts\n+++ b/web/api.ts\n@@ -1,2 +1,3 @@\n"
            "+const token = process.env.GITHUB_TOKEN;\n"
        ),
        expected_rule_hint="secret",
    ),
]
