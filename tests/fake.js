// Offline CLI stand-in. All files live under the test's temporary CODEX_HOME.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { randomUUID } = require("node:crypto");
const { spawn } = require("node:child_process");
const home = process.env.CODEX_HOME;
const args = process.argv.slice(2);

assert.ok(fs.existsSync(path.join(home, "fixture.png")));
assert.equal(process.env.OPENAI_API_KEY, undefined);
assert.equal(process.env.CODEX_API_KEY, undefined);

if (args.join(" ") === "login status") {
  if (process.env.FAKE_LOGIN === "none") process.exit(1);
  console.error(process.env.FAKE_LOGIN === "api" ? "API key" : "Logged in using ChatGPT");
} else if (args.join(" ") === "exec --help") {
  console.log("--json --ephemeral --ignore-user-config");
} else {
  assert.equal(args[0], "exec");
  assert.equal(args.at(-1), "-");
  assert.equal(args[args.indexOf("--sandbox") + 1], "read-only");
  for (const flag of ["--json", "--ephemeral", "--ignore-user-config"]) assert.ok(args.includes(flag));
  const request = fs.readFileSync(0, "utf8");
  const { prompt } = JSON.parse(request.trimEnd().split("\n").at(-1));
  assert.ok(!args.includes(prompt));
  if (prompt.startsWith("中文")) assert.equal(prompt, '中文 "x" & | $()\n--help');
  const id = randomUUID();
  console.log(JSON.stringify({ type: "thread.started", thread_id: id }));
  if (prompt === "fail") {
    console.error("private diagnostic, never expose to a client");
    process.exitCode = 1;
  } else {
    const dir = path.join(home, "generated_images", prompt === "wrong" ? randomUUID() : id);
    fs.mkdirSync(dir, { recursive: true });
    const bytes = fs.readFileSync(path.join(home, "fixture.png"));
    if (prompt !== "hang") fs.writeFileSync(path.join(dir, "call.png"), bytes);
    if (prompt === "many") fs.writeFileSync(path.join(dir, "two.png"), bytes);
    if (prompt === "bad") fs.writeFileSync(path.join(dir, "call.png"), "truncated");
    if (prompt === "wrong") {
      console.log(JSON.stringify({ type: "item.completed", item: { text: path.join(dir, "call.png") } }));
    }
    if (prompt === "hang" || prompt === "recover") {
      // The heartbeat must stop even though this grandchild doesn't hold any pipes open.
      spawn(process.execPath, ["-e", [
        "const fs = require('node:fs');",
        "const beat = require('node:path').join(process.env.CODEX_HOME, 'beat');",
        "setInterval(() => fs.appendFileSync(beat, 'x'), 70);",
        "setTimeout(() => process.exit(), 8000);",
      ].join("\n")], { stdio: "ignore" });
      setTimeout(() => process.exit(), 8000);
    } else {
      console.log(JSON.stringify({ type: "turn.completed" }));
    }
  }
}
