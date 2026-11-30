# 熬鹰资本跟单监控

GitHub 程序、Cloudflare Worker 和每两分钟触发计划已部署；Telegram 两项密钥待填写，通知尚未验收。

- 对象：熬鹰资本，项目 ID `5075281354358777856`。
- 方案：Cloudflare 每两分钟触发 GitHub Actions，发现公开新成交后发送 Telegram。
- 时区：Asia/Shanghai（北京时间）。
- 首次有效读取只建立基准；历史交易不作为新消息发送。
- 失败通知保留待发记录；接口读取失败不产生交易消息。
- 不需要币安账户密钥；程序只读取公开记录。

## 部署配置

部署仓库：`hewis123/binance-copy-monitor`。按原方案使用公开仓库；若改用私有仓库，需要先核对 Actions 额度。

GitHub Actions 仓库 Secrets：

| 名称 | 内容 |
| --- | --- |
| TELEGRAM_BOT_TOKEN | Telegram 机器人密钥 |
| TELEGRAM_CHAT_ID | 接收通知的聊天编号 |

Cloudflare 配置在 `cloudflare/wrangler.toml`，也可在控制台粘贴 `cloudflare/worker.mjs`：

| 名称 | 内容 |
| --- | --- |
| GITHUB_REPO | hewis123/binance-copy-monitor |
| GITHUB_REF | main |
| GITHUB_TOKEN | 限定此仓库、仅含 Actions 写权限的密钥，使用 Secret 类型 |
| Cron | */2 * * * * |

只有 Telegram 用户名不能确认私聊目标。需机器人密钥和其可联系的聊天编号，收件人先在机器人会话发送 /start。

## 上线验收

1. 创建目标仓库并上传当前程序，配置两项 Telegram Secrets。
2. 手动运行工作流，勾选测试消息，确认 Telegram 收到明确标注的“监控通知测试”。
3. 再运行一次普通监控，确认币安读取成功并生成 monitor-state 分支。
4. 部署 Cloudflare Worker 并设置定时触发，确认连续两轮自动运行成功。
5. 后续真实新增成交出现后，核对消息与币安记录。未出现新成交前，不声称已实测真实交易推送。

两分钟是检查间隔；币安更新、云端排队和通知发送都会增加延迟，不能保证即时送达。Cron 初次配置可能需要一段时间生效。

## 已完成的本地验证

- Python：32 项测试通过；本机 Python 3.9.6，工作流配置 Python 3.12，云端环境待验收。
- Worker：4 项测试通过，包括当前 GitHub API 的 200 与旧版 204 成功响应。
- 状态恢复：首次部署、恢复成功、查询故障、下载故障四种模拟通过。
- 2026-11-30 云端 Python 3.12 已实测币安接口成功，读取到 36 条公开成交。Telegram 送达尚未验收；两分钟计划已保存。
- 触发授权于 2027-02-28 到期，届时需更新 Cloudflare 的 GITHUB_TOKEN Secret。
- 测试与状态恢复验证均使用模拟数据，没有发送真实交易消息。

本地测试：

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
node --test cloudflare/worker.test.mjs
```

只验证真实接口且不发送通知：

```sh
PYTHONPATH=src python3 -m yingcapital_monitor --check-api
```

## 来源与修改

来源：RRWWZZ/yingcapital-position-monitor
固定版本：21cf396aa95cc4965114f9725c107c859843aac8
修改：仅保留指定交易员、北京时间、独立测试通知、恢复故障时停止、补齐 Cloudflare 触发器。

去重状态保存于 monitor-state 分支。通知成功与状态提交之间出现崩溃等极端故障，仍可能重发；停机超过公开历史窗口或短期成交超过接口单页容量，也可能漏报。

