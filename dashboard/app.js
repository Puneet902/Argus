const SETUP_PROMPT = `Set up https://github.com/Puneet902/Argus for me.
Read AGENTS.md and follow it: install Argus, connect it to you as an MCP server, and turn on its commit check in my project. If you're Claude Code or Codex, turn on its truth check too.

Ask me if I want the AI reviewer. If I do, I'll add my own GROQ_API_KEY to the .env file myself.

From then on:
1. Before writing code, call get_security_guidance and search_lessons.
2. Before editing files, call claim_work.
3. Before committing, call verify_change and fix anything it blocks.
4. After a merge, revert or failure, call report_outcome.`;

const INSTALL = `uv tool install git+https://github.com/Puneet902/Argus
argus hook`;
// Agents that let Argus check what they say when they're done.
const CHECKS_WORDS = ["claude-code", "codex"];
// name, robot colour, and the file that `argus connect` output goes in
const OWNERS = {
  any: ["Any agent", "#f58b3a"],
  "claude-code": ["Claude Code", "#ff9fc9", ".mcp.json"],
  codex: ["Codex", "#ff7466", "~/.codex/config.toml"],
  cursor: ["Cursor", "#6c95ff", ".cursor/mcp.json"],
  vscode: ["VS Code", "#8ccbff", ".vscode/mcp.json"],
  antigravity: ["Antigravity", "#bba6ff", "~/.gemini/antigravity/mcp_config.json"],
};

const $ = (id) => document.getElementById(id);

function choose(name) {
  const [label, , file] = OWNERS[name];
  const steps = file
    ? [["In your project, install him and check every commit", CHECKS_WORDS.includes(name) ? `${INSTALL}\nargus hook ${name}` : INSTALL], [`Print the settings for ${label}`, `argus connect ${name}`], [`Paste what it prints into <code>${file}</code>, then restart ${label}`]]
    : [["Paste this into your coding agent. It does the rest.", SETUP_PROMPT]];
  $("steps").classList.toggle("single", steps.length === 1);
  $("steps").innerHTML = steps.map(([title, text]) => `<li><p>${title}</p>${text ? `<div class="code"><pre>${text}</pre><button type="button" class="btn small orange">Copy</button></div>` : ""}</li>`).join("");
  document.querySelectorAll(".pick").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.name === name)));
}

$("picks").innerHTML = Object.entries(OWNERS).map(([name, [label, color]]) => `<button type="button" class="pick" data-name="${name}" style="--c:${color}">${window.robotFace(color)}${label}</button>`).join("");
$("picks").addEventListener("click", (e) => { const b = e.target.closest(".pick"); if (b) choose(b.dataset.name); });
$("steps").addEventListener("click", (e) => { const b = e.target.closest(".btn"); if (b) copy(b, b.previousElementSibling.textContent, "Copied"); });
choose("any");

async function copy(button, text, done) {
  const label = button.dataset.label || (button.dataset.label = button.textContent);
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = done;
  } catch {
    $("adopt").scrollIntoView();
    button.textContent = "Select the text and copy it";
  }
  setTimeout(() => { button.textContent = label; }, 2200);
}
$("heroCopy").addEventListener("click", (e) => copy(e.currentTarget, SETUP_PROMPT, "Copied. Paste it in your agent"));
