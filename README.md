# 熬鹰资本公开成交监控

已部署并完成通知与连续自动运行验收。监控对象为熬鹰资本，项目 ID `5075281354358777856`。

- Cloudflare 每两分钟触发 GitHub Actions。
- 新增公开成交仅在单条成交价值严格大于 50,000 USDT 时发送到已配置的 Telegram 私聊。
- 通知使用北京时间（Asia/Shanghai）。
- 首次运行建立历史基准，后续提醒新增成交；每个事件保存去重状态与待发送状态。
- 程序只读公开记录，不需要币安账户密钥。

## 运行与验收

[监控任务](https://github.com/hewis123/binance-copy-monitor/actions/workflows/monitor.yml)

[Telegram 通知机器人](https://t.me/yyyounghh_xbell_alerts_bot)

2026-11-30 北京时间验收结果：

| 项目 | 结果 |
| --- | --- |
| 币安公开成交读取 | 成功，36 条记录 |
| Telegram 通知测试 | 16:57:25，API 已确认发送明确标注的测试消息 |
| 定时运行 | 16:54、16:56、16:58 三轮均成功 |
| 去重状态 | monitor-state 分支保存成功，已初始化 36 条记录 |
| 下一轮恢复与去重 | 成功恢复原状态，无新增成交时保持安静 |
| 自动化测试 | Python 38 项、Worker 4 项通过 |

[通知测试记录](https://github.com/hewis123/binance-copy-monitor/actions/runs/46385168250)

[最近验收轮次](https://github.com/hewis123/binance-copy-monitor/actions/runs/46386213205)

通知与定时运行均已验收；交易员下一笔真实新增成交的提醒，需等待实际成交出现后核对。

## 配置

### 成交价值过滤（2026-12-01 生效）

单条成交价值 = 成交数量 × 成交价。只有 **> 50,000 USDT** 才推送，等于或低于门槛的开仓、加仓、减仓、平仓均过滤；不按保证金或盈亏筛选，也不累计小单。`1000PEPE` 使用接口的合约数量和对应报价直接相乘，不额外乘 1000。

过滤发生在发送前，已有待重试消息也遵守该规则。小额成交仍保存去重状态，避免下次重复处理。无法确认金额或不是 USDT 计价的记录不自动推送。手动连通性测试是明确标注的测试消息，不属于成交提醒。

GitHub Actions Repository Secrets：`TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`。实际值只保存在密钥配置中。

Cloudflare Worker：`fers-binance-copy-trigger`。变量 `GITHUB_REPO=hewis123/binance-copy-monitor`、`GITHUB_REF=main`；`GITHUB_TOKEN` 使用加密 Secret。

Cron：`*/2 * * * *`。

触发密钥仅授予本仓库 Actions 读写与必需的 Metadata 只读权限，2027-02-28 到期。到期前需更换 Cloudflare 的 `GITHUB_TOKEN`，否则定时触发会停止。

修改监控对象或暂停：编辑 `traders.json`；将 `enabled` 改为 `false` 可暂停该交易员。日常任务使用 `Monitor public operation records`；辅助绑定任务保留为手动工具。

## 运行边界

两分钟是检查间隔，币安更新、云端排队和 Telegram 发送会增加延迟，不能保证即时送达。接口失败时保留状态，通知临时失败时保留待发事件。发送成功到远端状态提交之间的极端故障仍可能导致重复；停机超过历史窗口或短期成交超过接口单页容量也可能漏报。

单向持仓记录未公开开平仓信息时，提醒注明开平待确认。

## 本地检查

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
node --test cloudflare/worker.test.mjs
PYTHONPATH=src python3 -m yingcapital_monitor --check-api
```

来源：RRWWZZ/yingcapital-position-monitor，初始固定版本 `21cf396aa95cc4965114f9725c107c859843aac8`。本部署限定指定交易员，使用北京时间，并补齐独立测试通知、状态恢复保护和 Cloudflare 触发器。
