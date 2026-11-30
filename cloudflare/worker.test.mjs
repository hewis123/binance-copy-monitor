import { test } from "node:test";
import assert from "node:assert/strict";
import { dispatchMonitor } from "./worker.mjs";

const env = {
  GITHUB_REPO: "hewis123/binance-copy-monitor",
  GITHUB_TOKEN: "test-secret",
  GITHUB_REF: "main",
};

test("仅向指定工作流发送触发请求", async () => {
  await dispatchMonitor(env, async (url, options) => {
    assert.equal(url, "https://api.github.com/repos/hewis123/binance-copy-monitor/actions/workflows/monitor.yml/dispatches");
    assert.equal(options.method, "POST");
    assert.equal(options.headers.Authorization, "Bearer test-secret");
    assert.deepEqual(JSON.parse(options.body), { ref: "main" });
    return new Response(null, { status: 204 });
  });
});

test("GitHub 拒绝触发时报告失败", async () => {
  await assert.rejects(
    dispatchMonitor(env, async () => new Response(null, { status: 403 })),
    /HTTP 403$/,
  );
});

test("兼容当前 GitHub API 返回的 200 成功状态", async () => {
  await dispatchMonitor(env, async () => new Response('{"workflow_run_id":123}', { status: 200 }));
});

test("缺少密钥时不发请求", async () => {
  let called = false;
  await assert.rejects(
    dispatchMonitor({ ...env, GITHUB_TOKEN: "" }, async () => { called = true; }),
    /GITHUB_TOKEN/,
  );
  assert.equal(called, false);
});
