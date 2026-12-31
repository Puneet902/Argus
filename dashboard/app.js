const EDITOR_CONFIGS = {
  cursor: {
    path: ".cursor/mcp.json",
    build: (token) => JSON.stringify({
      mcpServers: {
        argus: {
          command: "python",
          args: ["-m", "gateway"],
          env: {
            ARGUS_BEARER_TOKEN: token,
            GROQ_API_KEY: "${env:GROQ_API_KEY}",
            ARGUS_KAFKA_BOOTSTRAP: "localhost:9092"
          }
        }
      }
    }, null, 2)
  },
  claude: {
    path: "~/.claude/settings.json (or claude mcp add)",
    build: (token) => JSON.stringify({
      mcpServers: {
        argus: {
          type: "stdio",
          command: "python",
          args: ["-m", "gateway"],
          env: {
            ARGUS_BEARER_TOKEN: token,
            GROQ_API_KEY: "${GROQ_API_KEY}"
          }
        }
      }
    }, null, 2)
  },
  antigravity: {
    path: "~/.gemini/antigravity/mcp_config.json",
    build: (token) => JSON.stringify({
      mcpServers: {
        argus: {
          command: "python",
          args: ["-m", "gateway"],
          env: {
            ARGUS_BEARER_TOKEN: token,
            GROQ_API_KEY: "${GROQ_API_KEY}",
            ARGUS_KAFKA_BOOTSTRAP: "localhost:9092"
          }
        }
      }
    }, null, 2)
  },
  windsurf: {
    path: "~/.codeium/windsurf/mcp_config.json",
    build: (token) => JSON.stringify({
      mcpServers: {
        argus: {
          command: "python",
          args: ["-m", "gateway"],
          env: {
            ARGUS_BEARER_TOKEN: token,
            GROQ_API_KEY: "${GROQ_API_KEY}"
          }
        }
      }
    }, null, 2)
  },
  vscode: {
    path: ".vscode/mcp.json",
    build: (token) => JSON.stringify({
      servers: {
        argus: {
          type: "stdio",
          command: "python",
          args: ["-m", "gateway"],
          env: {
            ARGUS_BEARER_TOKEN: token,
            GROQ_API_KEY: "${env:GROQ_API_KEY}"
          }
        }
      }
    }, null, 2)
  }
};

const ARCH_LAYERS = {
  gateway: {
    title: "01 · MCP Gateway",
    desc: "Stateless FastMCP server validating every request against frozen Pydantic schemas, checking SHA-256 hashed bearer tokens, applying sliding-window rate limits, redacting secrets, and emitting one event to Kafka before returning.",
    module: "gateway/",
    file: "gateway/server.py",
    contract: "contracts/tools.py"
  },
  bus: {
    title: "02 · Kafka Event Backbone",
    desc: "Durable, ordered log across 6 topics (events, claims, findings, lessons, audit log, dead letter). Supports idempotent publishing, consumer retries with dead-letter routing, and full topic replay.",
    module: "bus/",
    file: "bus/client.py",
    contract: "contracts/events.py"
  },
  llm: {
    title: "03 · Provider-Agnostic Model Layer",
    desc: "Unified ModelRouter defaulting to Groq with OpenAI-compatible, Anthropic, Google Gemini, and Ollama adapters. Enforces prompt-injection delimiters, retries, JSON schema repair, fallback routing, and a hard monthly budget guard.",
    module: "llm/",
    file: "llm/router.py",
    contract: "contracts/interfaces.py"
  },
  knowledge: {
    title: "04 · Security Knowledge & Scanners",
    desc: "120 curated, versioned OWASP/CWE rules for Python and TypeScript indexed with hybrid cosine vector + BM25 + RRF search. Paired with unified diff parsing, built-in pattern/secret scanners, and Semgrep/Gitleaks adapters.",
    module: "knowledge/ + scanners/",
    file: "knowledge/store.py",
    contract: "contracts/domain.py"
  },
  graphs: {
    title: "05 · LangGraph Workers",
    desc: "Stateful workflows for Agentic RAG guidance (classify -> rewrite -> retrieve -> grade -> retry), Change Verifier (static scan + quoting judge), Coordination claims/conflicts, and Lessons memory with poisoning defense.",
    module: "graphs/",
    file: "graphs/guidance_graph.py",
    contract: "contracts/interfaces.py"
  },
  audit: {
    title: "06 · Tamper-Evident Audit Service",
    desc: "Append-only JSONL/DB store linking every event with SHA-256 prev_hash -> record_hash chaining. Any edit, deletion, insertion, or reorder is pinpointed at the exact broken index with full per-change replay.",
    module: "audit/",
    file: "audit/hashchain.py",
    contract: "contracts/interfaces.py"
  }
};

let activeEditor = "cursor";
const tokenInput = document.getElementById("tokenInput");
const configPath = document.getElementById("configPath");
const configCode = document.getElementById("configCode");
const copyConfigBtn = document.getElementById("copyConfigBtn");
const copyConfigLabel = document.getElementById("copyConfigLabel");

function renderConfig() {
  const token = (tokenInput.value || "argus_YOUR_AGENT_TOKEN").trim();
  const cfg = EDITOR_CONFIGS[activeEditor];
  configPath.textContent = cfg.path;
  configCode.textContent = cfg.build(token);
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeEditor = btn.dataset.editor;
    renderConfig();
  });
});

tokenInput.addEventListener("input", renderConfig);

copyConfigBtn.addEventListener("click", async () => {
  await navigator.clipboard.writeText(configCode.textContent);
  copyConfigBtn.classList.add("copied");
  copyConfigLabel.textContent = "Copied!";
  setTimeout(() => {
    copyConfigBtn.classList.remove("copied");
    copyConfigLabel.textContent = "Copy config";
  }, 1800);
});

document.querySelectorAll(".copy-inline").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const target = document.getElementById(btn.dataset.copyTarget);
    await navigator.clipboard.writeText(target.textContent);
    const prev = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => { btn.textContent = prev; }, 1500);
  });
});

// Architecture explorer
document.querySelectorAll(".arch-layer").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".arch-layer").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const info = ARCH_LAYERS[btn.dataset.layer];
    document.getElementById("archTitle").textContent = info.title;
    document.getElementById("archDesc").textContent = info.desc;
    document.getElementById("archModule").textContent = info.module;
    document.getElementById("archFile").textContent = info.file;
    document.getElementById("archContract").textContent = info.contract;
  });
});

// Audit hash-chain simulator
const BASE_RECORDS = [
  { idx: 0, type: "tool.get_security_guidance", payload: "area=input, rules=4", prev: "00000000...0000", hash: "7a4f19c2...8b31" },
  { idx: 1, type: "verifier.finding", payload: "decision=block, rule=PY-SQLI", prev: "7a4f19c2...8b31", hash: "e21c08d4...49aa" },
  { idx: 2, type: "lesson.created", payload: "outcome=security_finding", prev: "e21c08d4...49aa", hash: "9f52be11...c702" }
];

function renderChain(tampered = false) {
  const status = document.getElementById("chainStatus");
  const list = document.getElementById("chainList");
  list.innerHTML = "";

  BASE_RECORDS.forEach((rec, i) => {
    const isBroken = tampered && i >= 1;
    const payload = tampered && i === 1 ? "decision=pass  <-- TAMPERED!" : rec.payload;
    const hash = tampered && i === 1 ? "deadbeef...XXXX (MISMATCH)" : rec.hash;
    const prev = tampered && i === 2 ? "e21c08d4...49aa (BROKEN LINK)" : rec.prev;
    const el = document.createElement("div");
    el.className = "chain-node" + (isBroken ? " broken" : "");
    el.innerHTML = `
      <strong>#${rec.idx} · ${rec.type}</strong>
      <div>payload: ${payload}</div>
      <div>prev: ${prev}</div>
      <div>hash: ${hash}</div>
    `;
    list.appendChild(el);
  });

  if (tampered) {
    status.className = "status-pill invalid";
    status.textContent = "✖ TAMPER DETECTED at index 1 · Chain verification failed";
  } else {
    status.className = "status-pill valid";
    status.textContent = "● CHAIN VALID · 3/3 records verified";
  }
}

document.getElementById("tamperBtn").addEventListener("click", () => renderChain(true));
document.getElementById("resetChainBtn").addEventListener("click", () => renderChain(false));

renderConfig();
renderChain(false);
