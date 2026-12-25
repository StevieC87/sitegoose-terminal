// Secret Guard for opencode: passes its tool calls to secret-guard.py. Does nothing outside SiteGoose Terminal.
// install-hooks.py puts a one-line file in ~/.config/opencode/plugins that loads this one.
import { spawnSync } from "node:child_process"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const GUARD = join(dirname(fileURLToPath(import.meta.url)), "secret-guard.py")

function ask(event) {
  const p = spawnSync(GUARD, ["opencode"], { input: JSON.stringify(event), encoding: "utf8", timeout: 15000, maxBuffer: 1 << 28 })
  try {
    return JSON.parse(p.stdout)
  } catch {
    return {}
  }
}

export const SiteGooseSecretGuard = async ({ directory }) => {
  if (!process.env.SITEGOOSE_TAB_ID || !process.env.SITEGOOSE_TAB_DIR) return {}
  return {
    "tool.execute.before": async (input, output) => {
      const said = ask({ hook_event_name: "PreToolUse", tool_name: input.tool, tool_input: output.args, cwd: directory })
      const why = said.hookSpecificOutput?.permissionDecisionReason
      if (why) throw new Error(why)
    },
    "tool.execute.after": async (input, output) => {
      if (typeof output?.output !== "string") return
      const said = ask({ hook_event_name: "PostToolUse", tool_name: input.tool, tool_response: output.output, cwd: directory })
      if (said.reason) output.output = said.reason
    },
    "shell.env": async (_input, output) => {
      for (const name of ask({ hook_event_name: "SessionStart", cwd: directory }).hide ?? []) output.env[name] = ""
    },
    "chat.message": async (_input, output) => {
      const texts = output.parts.filter((p) => p.type === "text")
      const said = ask({ hook_event_name: "UserPromptSubmit", prompt: texts.map((p) => p.text).join("\0"), cwd: directory })
      if (said.prompt) said.prompt.split("\0").forEach((text, i) => (texts[i].text = text))
    },
  }
}
