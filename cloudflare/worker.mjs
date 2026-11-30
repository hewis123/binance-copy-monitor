export async function dispatchMonitor(env, fetcher = fetch) {
  if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(env.GITHUB_REPO || "")) {
    throw new Error("GITHUB_REPO 未配置或格式错误");
  }
  if (!env.GITHUB_TOKEN) throw new Error("缺少 GITHUB_TOKEN Secret");
  const response = await fetcher(
    `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/monitor.yml/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "FERS-Monitor",
        "X-GitHub-Api-Version": "2026-03-10",
      },
      body: JSON.stringify({ ref: env.GITHUB_REF || "main" }),
      signal: AbortSignal.timeout(15000),
    },
  );
  if (response.status !== 200 && response.status !== 204) {
    throw new Error(`GitHub workflow_dispatch HTTP ${response.status}`);
  }
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(dispatchMonitor(env));
  },
  async fetch() {
    // 不开放公开手动触发接口。
    return new Response("FERS 定时监控触发器", { status: 200 });
  },
};
