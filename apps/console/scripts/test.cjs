const { readdirSync } = require("node:fs");
const { spawnSync } = require("node:child_process");

// Node expands test arguments as globs, including brackets in dynamic route names.
const files = readdirSync("src", { recursive: true })
  .filter(file => /\.test\.(?:cjs|ts)$/.test(file))
  .map(file => "src/" + file.replaceAll("\\", "/").replace(/[[\]]/g, c => `[${c}]`)).sort();
if (!files.length) throw new Error("No console tests found under src.");
const result = spawnSync(process.execPath, ["--experimental-strip-types", "--test", "--test-concurrency=2", ...files], { stdio: "inherit", env: { ...process.env, SUPYMEM_MODE: "local" } });
if (result.error) console.error(result.error.message);
process.exit(result.status ?? 1);
