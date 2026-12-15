// The team's policy on every OpenCode tool call, before it runs, and the
// team's notes after it.
//
// a-team starts `opencode acp` with OPENCODE_CONFIG_DIR pointing at the
// directory above this one, so OpenCode loads this plugin beside whatever the
// user's own config has. ACP alone lets a client refuse only the calls an
// agent asks permission for, and a file read's request carries no path; here
// every call is seen with its full arguments, and a refusal reaches the model
// as the call's error, with the reason. The check itself is a-team's
// (ateam.runner_acp check -> ateam.policy), so it is the same rule every
// other runtime applies.
import { spawnSync } from "node:child_process"
import { mkdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"

const KEYS = (process.env.ATEAM_STRIP_KEYS || "").split(",").filter(Boolean)

export const AteamPolicy = async () => ({
  // How full the conversation is after each model step. Over ACP, OpenCode
  // reports it only when a turn ends, so a turn that ran 30 minutes to 102k
  // tokens was never told to hand over; the runner reads this file instead
  // (ateam.runner_acp, "handover").
  event: async ({ event }) => {
    const dir = process.env.ATEAM_TEAM_DIR, agent = process.env.ATEAM_AGENT
    const part = event?.type === "message.part.updated" ? event.properties?.part : null
    if (!dir || !agent || part?.type !== "step-finish" || !part.tokens) return
    const t = part.tokens
    const used = (t.input || 0) + (t.cache?.read || 0) + (t.cache?.write || 0)
    if (!used) return
    try {
      mkdirSync(join(dir, "acp_context"), { recursive: true })
      writeFileSync(join(dir, "acp_context", `${agent}.json`),
        JSON.stringify({ session: part.sessionID, used, ts: Date.now() / 1000 }))
    } catch {}
  },
  "tool.execute.before": async (input, output) => {
    const agent = process.env.ATEAM_AGENT
    const python = process.env.ATEAM_PYTHON_BIN
    if (!agent || !python) return
    const r = spawnSync(python, ["-m", "ateam.runner_acp", "check"], {
      input: JSON.stringify({ agent, tool: input.tool, args: output.args || {}, cwd: process.cwd() }),
      env: process.env, encoding: "utf8", timeout: 30000,
    })
    if (r.status === 2) throw new Error((r.stdout || "").trim() || "[refused by the team's policy]")
  },
  // What reaches the agent between steps (new mail, a repeated call, a
  // handover due): added to the result of the call it just made. Without
  // this, a note waited for the agent's next team tool call, and an agent
  // working in bash and files for many steps saw none.
  "tool.execute.after": async (input, output) => {
    const python = process.env.ATEAM_PYTHON_BIN
    if (!process.env.ATEAM_AGENT || !python || !output) return
    const r = spawnSync(python, ["-m", "ateam.runner_acp", "notes"], {
      env: process.env, encoding: "utf8", timeout: 15000,
    })
    const note = (r.stdout || "").trim()
    if (r.status === 0 && note) output.output = `${output.output ?? ""}\n\n${note}`
  },
  // Keys that run agents stay out of the commands agents run.
  "shell.env": async (input, output) => {
    if (!output || !output.env) return
    for (const k of KEYS) output.env[k] = ""
  },
})
