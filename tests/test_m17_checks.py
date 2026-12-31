"""Milestone 17: unsafe code Argus must catch, and ordinary code it must leave alone."""

from __future__ import annotations

import time

import pytest

from gateway.redaction import redact_secrets
from scanners import default_scanners

BAD = [
    ("a.py", 'q = f"SELECT * FROM users WHERE id = {uid}"\ncur.execute(q)'),
    ("a.py", 'cur.execute(\n    f"SELECT * FROM users WHERE id = {uid}"\n)'),
    ("a.py", 'cur.execute(\n    "SELECT * FROM t WHERE a = " + name\n)'),
    ("a.py", 'cur.execute("SELECT * FROM t WHERE a = {}".format(name))'),
    ("a.js", "db.query(`SELECT * FROM users WHERE id = ${req.params.id}`)"),
    ("a.js", 'db.query("SELECT * FROM users WHERE id = " + id)'),
    ("a.py", 'subprocess.run(\n    f"convert {name} out.png",\n    shell=True,\n)'),
    ("a.py", 'token = "".join(random.choice(chars) for _ in range(32))'),
    ("a.js", "const resetToken = Math.random().toString(36)"),
    ("a.py", 'return send_file("/uploads/" + request.args["name"])'),
    ("a.py", 'data = open(request.args["file"]).read()'),
    ("a.py", 'r = requests.get(request.args["url"])'),
    ("a.py", "tarfile.open(p).extractall(dest)"),
    ("a.py", 'CORS(app, origins="*", supports_credentials=True)'),
    ("a.py", 'return render_template_string(request.args["t"])'),
    ("a.py", 'return redirect(request.args["next"])'),
    ("a.js", "const f = new Function(req.body.code)"),
    ("a.py", "p = tempfile.mktemp()"),
    ("a.py", "digest = hashlib.sha1(password.encode()).hexdigest()"),
    ("a.py", "ctx = ssl._create_unverified_context()"),
    ("a.js", 'process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0"'),
    ("a.py", "client.set_missing_host_key_policy(paramiko.AutoAddPolicy())"),
    ("a.py", 'cfg = {"password": "Tr0ub4dor&3x"}'),
    (".env.py", 'DB = "postgres://admin:Tr0ub4dor3@db.acme.io/app"'),
    ("a.py", 'jwt.decode(t, options={"verify_signature": False})'),
    ("a.py", "exec(request.data)"),
    ("a.py", "obj = marshal.loads(blob)"),
    ("a.js", "document.write(location.hash)"),
    ("a.go", 'db.Query(fmt.Sprintf("SELECT * FROM users WHERE id = %s", id))'),
    ("A.java", 'stmt.executeQuery("SELECT * FROM users WHERE id = " + id);'),
    ("a.go", "&tls.Config{InsecureSkipVerify: true}"),
    ("a.php", 'mysqli_query($c, "SELECT * FROM users WHERE id = $id");'),
    ("a.py", "os.chmod(path, 0o777)"),
    ("a.py", "session.execute(text(f\"DELETE FROM carts WHERE owner = '{owner}'\"))"),
    ("a.py", 'sql = "UPDATE users SET name = \'" + name + "\' WHERE id = 1"'),
    ("a.py", 'query = f"""\n    SELECT *\n    FROM orders\n    WHERE email = \'{email}\'\n"""'),
    ("a.py", "df = pd.read_sql(f\"SELECT * FROM t WHERE day > '{day}'\", con)"),
    ("a.py", "User.objects.raw(\"SELECT * FROM u WHERE n = '%s'\" % n)"),
    ("a.py", 'os.popen("ping " + host)'),
    ("a.py", 'subprocess.check_output("ls " + d, shell=True)'),
    ("a.py", 'with open(os.path.join(BASE, request.args.get("f"))) as fh:'),
    ("a.py", 'return httpx.get(request.query_params["u"])'),
    (
        "a.py",
        'app.add_middleware(\n    CORSMiddleware,\n    allow_origins=["*"],\n    allow_credentials=True,\n)',
    ),
    ("a.py", "otp = random.randint(100000, 999999)"),
    ("a.py", "session.verify = False"),
    ("a.py", "subprocess.Popen(cmd, shell = True)"),
    ("a.py", 'REDIS = "redis://:s3cr3tPassw0rd@cache.acme.io:6379"'),
    (
        "a.py",
        'headers = {"Authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6.eyJzdWIiOiIxMjM0.abcDEF123456"}',
    ),
    ("a.py", "if user.password == password:"),
    ("a.py", 'app.secret_key = "dev-key-9912-prod"'),
    ("a.py", "lxml.etree.parse(f, etree.XMLParser(resolve_entities=True))"),
    ("a.ts", "await pool.query(`UPDATE users SET plan = '${plan}' WHERE id = 5`)"),
    ("a.ts", "const rows = await prisma.$queryRawUnsafe(`SELECT * FROM t WHERE id = ${id}`)"),
    ("a.ts", 'child_process.exec("git clone " + url)'),
    ("a.ts", "execSync(`tar xf ${file}`)"),
    ("a.ts", "res.sendFile(req.query.path)"),
    ("a.ts", 'fs.readFile("./data/" + req.params.name, cb)'),
    ("a.ts", "const r = await fetch(req.body.url)"),
    ("a.ts", "res.redirect(req.query.next)"),
    ("a.ts", "element.outerHTML = userInput"),
    ("a.ts", 'app.use(cors({ origin: "*", credentials: true }))'),
    ("a.ts", "const sessionId = Math.random().toString()"),
    ("a.ts", 'jwt.verify(t, key, { algorithms: ["none"] })'),
    ("a.ts", "eval(req.body.expr)"),
    ("a.ts", 'el.insertAdjacentHTML("beforeend", msg)'),
    ("a.ts", 'const apiKey = "live' + '_8f7d6a5b4c3d2e1f"'),
]
FINE = [
    ("a.py", 'cur.execute("SELECT * FROM t WHERE a = %s", (name,))'),
    ("a.py", 'cur.execute(\n    "SELECT * FROM t WHERE a = %s",\n    (name,),\n)'),
    ("a.py", 'q = f"Selected {n} rows"\nlog.info(q)'),
    ("a.py", 'q = "SELECT * FROM t"\ncur.execute(q)'),
    ("a.js", 'db.query("SELECT * FROM users WHERE id = $1", [id])'),
    ("a.py", "color = random.choice(COLORS)"),
    ("a.js", "const x = Math.random() * width"),
    ("a.py", "r = requests.get(API_URL, timeout=5)"),
    ("a.py", 'return redirect(url_for("home"))'),
    ("a.py", 'data = open("config.json").read()'),
    ("a.js", "const m = pattern.exec(text)"),
    ("a.py", 'password = os.environ["DB_PASSWORD"]'),
    ("a.ts", "interface A { password: string }"),
    ("a.html", '<label>password: "enter it"</label>'),
    ("a.py", 'tarfile.open(p).extractall(dest, filter="data")'),
    ("a.py", 'CORS(app, origins="https://a.example")'),
    ("a.py", "digest = hashlib.sha256(data).hexdigest()"),
    ("a.py", 'DB = "postgres://user:password@localhost/app"'),
    ("a.py", "def execute(self, sql): ..."),
    ("README.md", "Never call eval(x) on input."),
    ("a.py", "token_count = random.randint(1, 5)"),
    ("a.py", "cur.execute(QUERY.format(table=TABLE))"),
    ("a.py", "session.execute(select(User).where(User.id == uid))"),
    ("a.py", 'log.info("update %s set to %s", a, b)'),
    ("a.py", 'msg = f"Selected {n} items from cart where total = {total}"'),
    ("a.py", 'sql = f"SELECT * FROM t WHERE id IN ({marks})"'),
    ("a.py", 'cur.execute("DELETE FROM t WHERE id = ?", [i])'),
    ("a.py", 'subprocess.run(["git", "clone", url], check=True)'),
    ("a.py", "with open(path) as f:"),
    ("a.py", "password = getpass.getpass()"),
    ("a.py", 'password = config["db"]["password"]'),
    ("a.py", 'return redirect("/login")'),
    ("a.py", 'open(os.path.join(D, secure_filename(request.args["f"])))'),
    ("a.py", "token = secrets.token_urlsafe(32)"),
    ("a.py", "index = random.randint(0, 9)"),
    ("a.py", 'DB = "postgresql://user:pass@db/app"'),
    ("a.py", "requests.post(url, json=request.json)"),
    ("a.py", "yaml.load(\n    f,\n    Loader=yaml.SafeLoader,\n)"),
    ("a.py", "zipfile.ZipFile(p).extractall(d)"),
    ("a.py", "model.eval()"),
    ("a.py", "executor.exec(task)"),
    ("a.ts", "const x = `Update ${name} set`"),
    ("a.ts", 'db.query("SELECT * FROM t WHERE id = $1 AND a = $2", [a, b])'),
    ("a.ts", "await sql`SELECT * FROM t WHERE id = ${id}`"),
    ("a.ts", "const { password } = req.body"),
    ("a.ts", "regex.exec(req.query.q)"),
    ("a.ts", 'fetch("/api/user")'),
    ("a.ts", "fetch(`${API}/users`)"),
    ("a.ts", "el.textContent = msg"),
    ("a.ts", "const key = Math.random()"),
    ("a.ts", "type P = { apiKey: string }"),
    ("a.ts", "password: z.string().min(8)"),
    ("a.ts", 'res.redirect("/")'),
]


def rules(path: str, code: str) -> list[str]:
    return [f.rule_id for s in default_scanners() for f in s.scan(path, code)]


@pytest.mark.parametrize(("path", "code"), BAD)
def test_unsafe_code_is_caught(path: str, code: str) -> None:
    assert rules(path, code)


@pytest.mark.parametrize(("path", "code"), FINE)
def test_ordinary_code_is_left_alone(path: str, code: str) -> None:
    assert rules(path, code) == []


def test_a_problem_is_reported_once_on_its_own_line() -> None:
    code = 'cur.execute(\n    f"SELECT * FROM t WHERE id = {uid}",\n)\nx = 1\neval(data)'
    found = [(f.rule_id, f.line_number) for s in default_scanners() for f in s.scan("a.py", code)]
    assert ("PY-EVAL", 5) in found
    assert {line for _, line in found} <= {1, 2, 5}
    one_line = 'cur.execute(f"SELECT * FROM t WHERE id = {uid}")'
    assert rules("a.py", one_line) == ["PY-SQLI"]


@pytest.mark.parametrize(
    "piece",
    [
        "`select ",
        'f"select a from = ',
        "\"'",
        "open(",
        'origin="*"',
        "token=",
        "postgres://a:",
        "(,\n",
    ],
)
def test_hostile_text_cannot_freeze_a_check(piece: str) -> None:
    started = time.perf_counter()
    rules("a.py", piece * (200_000 // len(piece)))
    assert time.perf_counter() - started < 10


def test_new_kinds_of_secret_are_removed_before_leaving_the_computer() -> None:
    pieces = ["sk_" + "live_" + "a1B2c3D4e5F6g7H8", "xox" + "b-1234567890-abcdef", "Tr0ub4dor3x"]
    text = f"{pieces[0]} {pieces[1]} postgres://admin:{pieces[2]}@db.acme.io/app"
    assert not any(p in redact_secrets(text) for p in pieces)
    assert "db.acme.io" in redact_secrets(text)
