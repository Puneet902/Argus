const SETUP_PROMPT = `Set up https://github.com/Puneet902/Argus for me.
Read AGENTS.md and CLAUDE.md, install dependencies with uv, copy .env.example to .env,
ask me for my own GROQ_API_KEY (never commit .env), run pytest to verify everything,
and connect the Argus MCP server (python -m gateway).

Use Argus tools during development:
1. Call get_security_guidance & search_lessons before writing code.
2. Call check_conflicts & claim_work before editing shared files.
3. Call verify_change after editing code (block on quoted evidence).
4. Call optimize_context (concise/caveman) to save tokens while keeping code verbatim.
5. Call report_outcome after merge/revert and get_audit_trail to replay history.`;

const STEPS = [
  {
    label: "01 · AGENTIC RAG GUIDANCE",
    color: "#1fcf9f",
    title: "Retrieve rules before a single line is written.",
    desc: "The guidance graph classifies the task, rewrites queries, searches 120 OWASP/CWE rules with hybrid BM25 + vector ranking, grades relevance, and retries up to two times before returning cited examples.",
    tool: "get_security_guidance",
    file: "guidance_graph.py",
    code: `{
  "language": "python",
  "framework": "fastapi",
  "risk_areas": ["input", "auth"],
  "retries_used": 0,
  "rules": [
    {
      "rule_id": "INP-001",
      "rule_version": "1.0.0",
      "title": "Use parameterized SQL queries",
      "good_example": "cursor.execute(\\"SELECT * FROM users WHERE id = %s\\", (uid,))"
    }
  ]
}`
  },
  {
    label: "02 · MULTI-AGENT COORDINATION",
    color: "#3d6bff",
    title: "Stop two coding agents from colliding silently.",
    desc: "Before editing, Codex or Claude Code claims paths with a TTL expiry on Kafka. Overlapping files return hard file-level warnings; nearby files trigger directory warnings. Path traversal is rejected outright.",
    tool: "claim_work + check_conflicts",
    file: "conflict.py",
    code: `{
  "has_conflicts": true,
  "warnings": [
    {
      "path": "src/auth.py",
      "conflicting_agent_id": "dev-a-codex",
      "level": "file",
      "reason": "Refactor JWT verification middleware",
      "expires_at": "2026-12-31T17:00:00Z"
    }
  ]
}`
  },
  {
    label: "03 · VERBATIM-QUOTED VERIFIER",
    color: "#a078ff",
    title: "Block bad diffs with proof — never hallucinations.",
    desc: "Parses unified diffs, runs Semgrep, Gitleaks, and built-in analyzers, then asks the LLM judge to quote exact added lines. Any finding without a verbatim match in the diff is discarded automatically.",
    tool: "verify_change",
    file: "verifier_graph.py",
    code: `{
  "change_id": "pr-42",
  "decision": "block",
  "findings": [
    {
      "tool": "argus-pattern",
      "rule_id": "PY-SQLI",
      "file_path": "app/db.py",
      "line_number": 14,
      "quoted_line": "cursor.execute(f\\"SELECT * FROM users WHERE id={uid}\\")",
      "verified_quote": true
    }
  ]
}`
  },
  {
    label: "04 · LESSONS MEMORY + POISON DEFENSE",
    color: "#c6f24e",
    title: "Turn every revert into memory for the next agent.",
    desc: "Reverts, test failures, and findings become confidence-scored lessons searchable across sessions. Poisoning defense quarantines malicious attempts to weaken curated security rules.",
    tool: "report_outcome + search_lessons",
    file: "lessons_graph.py",
    code: `{
  "lesson_id": "lsn_a8f29c140e",
  "outcome": "reverted",
  "confidence": 0.85,
  "verified": true,
  "flagged_poison": false,
  "summary": "Reverted SQL change: f-string interpolation broke parameterized query invariant."
}`
  },
  {
    label: "05 · TAMPER-EVIDENT AUDIT & TOKEN SAVER",
    color: "#dcc894",
    title: "Replay every change and trim wasted tokens.",
    desc: "Every action is SHA-256 hash-chained in append-only storage so edits, deletions, and reorders pinpoint the exact broken index. optimize_context trims filler in concise or caveman mode while keeping code verbatim.",
    tool: "get_audit_trail + optimize_context",
    file: "hashchain.py",
    code: `{
  "repo": "org/app",
  "change_id": "pr-42",
  "chain_valid": true,
  "broken_index": null,
  "records": 4,
  "token_saver": {
    "mode": "caveman",
    "savings_pct": 44.2,
    "preserve_code": true
  }
}`
  }
];

const EDITOR_CONFIGS = {
  cursor: {
    path: ".cursor/mcp.json",
    code: `{
  "mcpServers": {
    "argus": {
      "command": "python",
      "args": ["-m", "gateway"],
      "env": {
        "GROQ_API_KEY": "\${env:GROQ_API_KEY}",
        "ARGUS_KAFKA_BOOTSTRAP": "localhost:9092"
      }
    }
  }
}`
  },
  claude: {
    path: "~/.claude/settings.json",
    code: `{
  "mcpServers": {
    "argus": {
      "type": "stdio",
      "command": "python",
      "args": ["-m", "gateway"],
      "env": {
        "GROQ_API_KEY": "\${GROQ_API_KEY}"
      }
    }
  }
}`
  },
  antigravity: {
    path: "~/.gemini/antigravity/mcp_config.json",
    code: `{
  "mcpServers": {
    "argus": {
      "command": "python",
      "args": ["-m", "gateway"],
      "env": {
        "GROQ_API_KEY": "\${GROQ_API_KEY}",
        "ARGUS_KAFKA_BOOTSTRAP": "localhost:9092"
      }
    }
  }
}`
  },
  vscode: {
    path: ".vscode/mcp.json",
    code: `{
  "servers": {
    "argus": {
      "type": "stdio",
      "command": "python",
      "args": ["-m", "gateway"],
      "env": {
        "GROQ_API_KEY": "\${env:GROQ_API_KEY}"
      }
    }
  }
}`
  }
};

// Announcement dismiss
document.getElementById("closeAnnounce").addEventListener("click", () => {
  document.getElementById("announceBar").style.display = "none";
});

// Prompt modal
const modal = document.getElementById("promptModal");
document.querySelectorAll(".open-prompt-btn").forEach((btn) => {
  btn.addEventListener("click", () => { modal.hidden = false; });
});
document.getElementById("closeModal").addEventListener("click", () => { modal.hidden = true; });
modal.addEventListener("click", (e) => { if (e.target === modal) modal.hidden = true; });

async function copyText(text, btn, doneLabel = "Copied") {
  await navigator.clipboard.writeText(text);
  if (!btn) return;
  const orig = btn.textContent;
  btn.classList.add("copied");
  if (orig && orig.trim()) btn.textContent = doneLabel;
  setTimeout(() => {
    btn.classList.remove("copied");
    if (orig && orig.trim()) btn.textContent = orig;
  }, 1600);
}

document.getElementById("heroCopyBtn").addEventListener("click", (e) => {
  copyText(SETUP_PROMPT, e.currentTarget);
});
document.getElementById("copyModalPromptBtn").addEventListener("click", (e) => {
  copyText(SETUP_PROMPT, e.currentTarget, "Copied prompt!");
});

// Step tabs
let currentStep = 0;
function renderStep(idx) {
  currentStep = idx;
  const s = STEPS[idx];
  document.getElementById("stepLabel").textContent = s.label;
  document.getElementById("stepLabel").style.color = s.color;
  document.getElementById("stepTitle").textContent = s.title;
  document.getElementById("stepDesc").textContent = s.desc;
  document.getElementById("stepToolChip").textContent = s.tool;
  document.getElementById("previewTitle").textContent = s.file;
  document.getElementById("previewCode").textContent = s.code;
}
document.querySelectorAll(".step-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".step-tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    renderStep(Number(tab.dataset.step));
  });
});
document.getElementById("copyStepPromptBtn").addEventListener("click", (e) => {
  const s = STEPS[currentStep];
  copyText(`Use Argus tool ${s.tool} for this task: `, e.currentTarget, "Copied!");
});

// Editor configs
let activeEditor = "cursor";
function renderEditor() {
  const cfg = EDITOR_CONFIGS[activeEditor];
  document.getElementById("editorPath").textContent = cfg.path;
  document.getElementById("editorConfigCode").textContent = cfg.code;
}
document.querySelectorAll(".e-tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".e-tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeEditor = btn.dataset.editor;
    renderEditor();
  });
});
document.getElementById("copyEditorConfig").addEventListener("click", (e) => {
  copyText(EDITOR_CONFIGS[activeEditor].code, e.currentTarget, "Copied!");
});
document.querySelectorAll("[data-copy-text]").forEach((btn) => {
  btn.addEventListener("click", () => copyText(btn.dataset.copyText, btn, "Copied!"));
});

// Audit tamper simulator
const CHAIN = [
  { idx: 0, type: "tool.get_security_guidance", payload: "area=input, rules=4", prev: "00000000…0000", hash: "7a4f19c2…8b31" },
  { idx: 1, type: "verifier.finding", payload: "decision=block, rule=PY-SQLI", prev: "7a4f19c2…8b31", hash: "e21c08d4…49aa" },
  { idx: 2, type: "lesson.created", payload: "outcome=reverted", prev: "e21c08d4…49aa", hash: "9f52be11…c702" }
];
function renderChain(tampered) {
  const status = document.getElementById("chainStatus");
  const container = document.getElementById("chainCards");
  container.innerHTML = "";
  CHAIN.forEach((rec, i) => {
    const broken = tampered && i >= 1;
    const card = document.createElement("div");
    card.className = "chain-card" + (broken ? " broken" : "");
    card.innerHTML = `
      <strong>#${rec.idx} · ${rec.type}</strong>
      <div>payload: ${tampered && i === 1 ? "decision=pass  ← TAMPERED" : rec.payload}</div>
      <div>prev: ${tampered && i === 2 ? "e21c08d4…49aa (BROKEN)" : rec.prev}</div>
      <div>hash: ${tampered && i === 1 ? "deadbeef…XXXX (MISMATCH)" : rec.hash}</div>
    `;
    container.appendChild(card);
  });
  status.className = "chain-status " + (tampered ? "invalid" : "valid");
  status.textContent = tampered
    ? "✖ TAMPER DETECTED at index 1 · Chain failed"
    : "● CHAIN VALID · 3/3 records verified";
}
document.getElementById("tamperBtn").addEventListener("click", () => renderChain(true));
document.getElementById("resetBtn").addEventListener("click", () => renderChain(false));

renderStep(0);
renderEditor();
renderChain(false);

// 3D perspective tilt on bone stone card
const stoneCard = document.querySelector(".stone-card");
const stoneFrame = document.querySelector(".stone-frame");
if (stoneCard && stoneFrame) {
  stoneFrame.addEventListener("mousemove", (e) => {
    const r = stoneFrame.getBoundingClientRect();
    const rx = ((e.clientY - r.top) / r.height - 0.5) * -10;
    const ry = ((e.clientX - r.left) / r.width - 0.5) * 12;
    stoneCard.style.transform = `rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
  });
  stoneFrame.addEventListener("mouseleave", () => {
    stoneCard.style.transform = "rotateX(0deg) rotateY(0deg)";
  });
}

// Crisp scroll-reveal animations
const observer = new IntersectionObserver(
  (entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add("in");
        observer.unobserve(entry.target);
      }
    });
  },
  { threshold: 0.12 }
);
document.querySelectorAll(".section, .lime-banner").forEach((el) => {
  el.classList.add("reveal");
  observer.observe(el);
});
