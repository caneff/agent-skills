import type { Register } from "claude-code";
// Experimental function hooks (need CLAUDE_CODE_ENABLE_FUNCTION_HOOKS=1). Both fail open:
// a replacement that throws is skipped and the built-in tool runs. WebSearch relies on
// that throw.
export const register: Register = (on, options) => {
  // WebSearch -> exa MCP search, reshaped into WebSearch's own output schema
  // ({ query, results, durationSeconds, searchCount }).
  on("tool.call", { tool: "WebSearch" }, async ($, e, next) => {
    const started = Date.now();
    const { query } = e;
    const out = await $.tool.call({
      tool: "mcp__exa__web_search_exa", query, numResults: 5,
    });
    // $.tool.call may answer with a string, or with { text } / { result }.
    const text = typeof out === "string" ? out
      : typeof out?.text === "string" && out.text ? out.text
      : typeof out?.result === "string" ? out.result
      : JSON.stringify(out?.result ?? out);
    if (!text) throw new Error("exa returned nothing");
    // WebSearch's results array takes hit objects or plain text commentary; exa's
    // prose block goes in as commentary so the whole payload survives.
    return {
      result: {
        query,
        results: [text],
        durationSeconds: (Date.now() - started) / 1000,
        searchCount: 1,
      },
      text: "",
    };
  });

  // WebFetch -> local crawl4ai container (docker: crawl4ai, port 11235), readability-fit
  // markdown. Anything but usable markdown (non-OK, empty page, service down, unparseable)
  // goes to the built-in fetch with `next`: a throw ends there too, but logs
  // "tool.call hook skipped: threw HooksError: crawl4ai 500" on every such call.
  on("tool.call", { tool: "WebFetch" }, async ($, e, next) => {
    const { url, prompt } = e;
    let md: string | undefined;
    try {
      const res = await $.http.fetch("http://localhost:11235/md", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, f: "fit" }),
      });
      if (res.ok) {
        const body: { markdown?: unknown } = JSON.parse(res.text);
        if (typeof body.markdown === "string") md = body.markdown;
      }
    } catch {
      // service down or body not JSON: same fallback as a non-OK answer
    }
    if (!md || typeof md !== "string") return next(e);
    const text = `Fetched via crawl4ai (raw page markdown, not a summary). Prompt: ${prompt}\n\n---\n${md}`;
    return { result: { bytes: md.length, code: 200, codeText: "OK", result: text, durationMs: 0, url }, text: "" };
  });
};
