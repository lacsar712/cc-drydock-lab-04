# drydock-04 证据总清单 · 正式签发作废草案闸

骨签：`drydock-04-正式签发作废草案闸`
工程形态：**Side A（封板选定，两侧不得并开）**——正式签发闸键进 `cert_gate_snapshots`
坞检快照表并拒回刷，列表改读**独占正式证集合**；可点草案残留影走独立只读投影口
`/api/certificates/draft-archive`。Side B（旁路账册双写两轨、总览读旁路指纹集）
在封板时被否决，仅保留只读影子对账 `services/cert_reconcile.py`，不写任何旁路账。

## 1. TDD 红→绿证据

| 阶段 | 文件 | 结果 |
|---|---|---|
| 首次全量红（overlay/9p 慢 fs，256s） | `red_pytest_first_full_slowfs.log` | 11 failed / 3 passed |
| 主红灯（tmpfs 实验室，1.37s） | `red_pytest.log` | **12 failed / 2 passed**：`test_dd_f04_a/b/c` 全部契约用例红（新口 `Not Found`、缺 `cert_gate_snapshots` 表、缺 `cert_reconcile` 等） |
| 04 三文件绿 | `green_pytest_step1.log` | 14 passed |
| 全量绿（过程中） | `green_pytest_full.log` | 18 passed |
| **最终全量绿** | `green_pytest_final.log` | **18 passed in 4.52s**（含既有 test_main_chain / test_seed 无回归） |

测试：`tests/test_dd_f04_a.py`（6，失败测甲：签发后草案钮仍可点→双口契约/可读拒因/observer 403）、
`tests/test_dd_f04_b.py`（5，失败测乙：三处假绿分属 seaworth_cert/ship_registry/exit_survey，
defect_triage 零耦合钉死）、`tests/test_dd_f04_c.py`（3，争用测：20 轮 issue-vs-archive +
10 轮双签发 + HTTP 兜底，线程 Barrier 真实争用）、支撑 `tests/dd04_support.py`（隔离 tmpfs 库 + TestClient）。

## 2. 五页收工巡检（顺序：适航放行证→船名册→出坞贯验→缺陷分级→扣留匣）

- 脚本：`/workspace/scripts/patrol_dd04.py`（stdlib HTTP，幂等执行恒岳夹具）
- 报告：`patrol_report.json`（**28/28 PASS**，耗时 0.18s，`time_self_check=通过`）
- 人读日志：`patrol_log.txt`、控制台 `patrol_run_console.log`、服务日志 `patrol_server.log`
- 关键断言：恒岳（ship_id=4, IMO 9022881）签发 `SWC-2026-044-DR → SWC-2026-044-FM`，
  闸键 `drydock-04-GATE-S0004-C000004`，指纹 `123697f16427d90d`；
  D 当场拆为「作废」`actionable=false`；旧正式 `SWC-2025-901-FM` 同事务被替代入影；
  重复 issue/archive 均 `409 GATE_CURSOR_SPLIT` 且拒因可读；observer 双写 403；
  船名册行挂 FM+闸键、`/api/ships/4/cert-readiness` formal-exclusive=true；
  出坞单 `EX-DD04-PATROL-083841` checklist `cert_ready=true` 且未 complete；
  缺陷巡逻船 A 级缺陷已确认仍 draft_only（defect_triage 不救齐）；
  `VAULT-HOLD-07` 仍「扣留中」且 held_items 含「旧适航证正本」；全量对账 misclassified=0。

## 3. 正式/草案分列录屏（无浏览器环境的分列帧证据）

- `screen_split_dd04.txt` —— 4 帧双栏文本录屏（F0 签发前夹具复现 → F1 签发后双轨 →
  F2 陈旧重放 409 → F3 observer 403），每帧左列正式独占口、右列草案影口原文渲染
- `screen_split_dd04.json` —— 同构结构化帧数据
- `screen_split_dd04.html` —— 自包含双列 HTML 帧（可直接浏览器打开/打印）
- 浏览器引擎渲染验证（本机无系统浏览器库且无 root）：
  - `dd04_screenshot.py` + playwright/chromium 已尝试；驱动缺 `libatomic.so.1`
    （已用户态解压 `libatomic1` 解决）后 chromium 又缺 `libglib-2.0.so.0` 等整套系统库，
    最小 Debian 镜像无 sudo，截图未产出；原始受阻记录 `screenshot_status.json`。
  - 改用 **jsdom 24 真实执行 `common.js` + `seaworth_cert.js`** 对 12923 活服务渲染：
    `jsdom_render_smoke.json` / `jsdom_smoke_console.log` —— **11/11 PASS、零 page error**
    （导航 8 项高亮、dispatcher 横幅、闸态条、正式表 FM+闸键、恒岳证卡自动露出含指纹/IMO、
    D 与旧 FM 行双禁用按钮+拒因、活动草案 `SWC-2026-033-DR` 输入框默认 `SWC-2026-033-FM`
    且按钮可用、卡片点击正常）。脚本：`scripts/dd04_jsdom_smoke.js`。

## 4. 并发双请求脚本 race_dd_cert_void_04（P6=120，目标 >110，连跑三轮）

- 脚本：`/workspace/scripts/race_dd_cert_void_04.py`（每轮 120 对独立船/草案，
  240 线程在 `Barrier(240)` 同刻发 issue vs archive 打同一草案游标；逐对双读口回读裁决）
- 三轮日志：`race_p6_round1.log` / `race_p6_round2.log` / `race_p6_round3.log`
- 逐轮 JSON：`race_report_round1-083907.json`、`race_report_round2-083919.json`、
  `race_report_round3-083923.json`（`race_report_latest.json` 为第三轮全量）
- 汇总：`race_p6_three_rounds_summary.json`

| 轮次 | p6 对 | 请求 | issue 胜 | archive 胜 | 双成功 | 双失败 | 拒因不可读 | 违例 | 结论 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 120 | 240 | 61 | 59 | 0 | 0 | 0 | 0 | PASS |
| 2 | 120 | 240 | 67 | 53 | 0 | 0 | 0 | 0 | PASS |
| 3 | 120 | 240 | 75 | 45 | 0 | 0 | 0 | 0 | PASS |
| **合计** | **360（>110）** | **720** | 203 | 157 | **0** | **0** | **0** | **0** | **三轮全 PASS** |

每轮后全库 `reconcile.summary.misclassified=0`（第三轮累计 364 船：formal_ready 204 =
203 个签发胜对 + 种子恒岳旧正式回填闸；draft_only 158 = 157 归档胜对 + 种子浙甬运7 草案）。

## 5. 同事务双写联查影子对账-04

- 模块：`backend/services/cert_reconcile.py`（单只读事务内 JOIN ships/certs/最新闸；
  影子项 `track=draft-shadow, counts_as_formal=false`；flags：
  DRAFT_SHADOW_ONLY / MULTIPLE_FORMAL_ROWS / GATE_FINGERPRINT_MISMATCH / GATE_KEY_BONE_MISMATCH）
- 脚本：`/workspace/scripts/shadow_reconcile_dd04.py`
- 产物：`shadow_reconcile.json`（对巡检库 `/dev/shm/dd04-patrol-data`：
  summary `{ships:5, formal_ready:1, draft_only:2, misclassified:0}`；
  恒岳 `formal_ready=true, gate_key=drydock-04-GATE-S0004-C000004, formal_cert_no=SWC-2026-044-FM, shadow_count=2`）
- HTTP 同构口：`GET /api/certificates/reconcile`（巡检与压测均已调用）

## 6. 复现命令

```bash
# 测试（红/绿均可在 tests/ 下复跑；Lab 优先 /dev/shm tmpfs）
python3 -m pytest tests/test_dd_f04_a.py tests/test_dd_f04_b.py tests/test_dd_f04_c.py -q
python3 -m pytest tests/ -q

# 巡检服务（五页巡检 + 分列帧）
DRYDOCK_DATA=/dev/shm/dd04-patrol-data DRYDOCK_FRONTEND=/workspace/frontend \
  PYTHONPATH=/workspace/backend \
  python3 -m uvicorn main:app --host 127.0.0.1 --port 12923 --app-dir /workspace/backend
python3 scripts/patrol_dd04.py http://127.0.0.1:12923
python3 scripts/shadow_reconcile_dd04.py --data-dir /dev/shm/dd04-patrol-data

# 压测服务 + 三轮
DRYDOCK_DATA=/dev/shm/dd04-race-data PYTHONPATH=/workspace/backend \
  python3 -m uvicorn main:app --host 127.0.0.1 --port 12925 --app-dir /workspace/backend
for r in 1 2 3; do python3 scripts/race_dd_cert_void_04.py --base-url http://127.0.0.1:12925 --p6 120; done

# jsdom 前端渲染冒烟（需 jsdom，默认路径 /home/node/dd04-jsdom/node_modules/jsdom）
node scripts/dd04_jsdom_smoke.js
```

账号：`dispatcher/drydock`（可写）、`observer/drydock`（只读 403）。
