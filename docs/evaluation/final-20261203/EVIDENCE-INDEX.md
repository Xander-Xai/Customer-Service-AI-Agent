# 评测证据索引 / Evidence index（final-20261203）

本目录下的每个 `evidence/*.json` 都是**派生的、带哈希锚定的索引**：它记录某一评测阶段在本地跑出的指标、逐案结论与用量/时延聚合，并锚定原始 `report.json` 的 SHA-256。

**原始报告不进入版本库**：完整 `report.json` 仍只保留在本地 `artifacts/` 树下（`artifacts/eval/` 已被 `.gitignore` 忽略，单阶段原始报告 0.1–2 MB，完整队列数十 MB）。

因此本索引是**派生数据**：审阅者可用下表的 `report_sha256` 在自己的本地跑对应目录，校验 `sha256sum <report.json>` 是否等于表中值，从而把公开文档里的任何数字绑定到一次具体的历史执行；反过来，本仓库不携带任何 provider 响应、提示词、工具参数或用户自由文本。

生成工具：`scripts/build_evidence_bundle.py`（bundle schema `eval-evidence-bundle/v1`）

派生文件**不写入任何本地构建时间戳**：同一份原始报告必然产出字节一致的 evidence JSON，因此下表中的 `sha256(evidence)` 可直接比对。

## 重新生成 / Regeneration

```bash
python3 scripts/build_evidence_bundle.py --root artifacts/eval/final-20261203/17-final-frozen-20261203 --root artifacts/eval/final-20261203/13-retest-20261203 --root artifacts/eval/final-20261203/09-usage-probe --root artifacts/eval/final-20261203/10-ttft --root artifacts/eval/final-20261203/11-concurrency --root artifacts/eval/final-20261203/14-cache-behavior --out-dir docs/evaluation/final-20261203/evidence --index docs/evaluation/final-20261203/EVIDENCE-INDEX.md
```

单文件大小上限 `--max-bytes 3000000`（默认 3 MB）。脚本不写入任何本地构建时间戳：同一份原始报告必然产出字节一致的 evidence JSON。

## 文件清单 / Bundle contents

`sha256(evidence)` 是本仓库里该派生文件自身的哈希；`report_sha256` 是本地原始 `report.json` 的哈希（原始文件不在版本库内）。

| evidence 文件 | stage | root | stage status | trials | `sha256(evidence)` | `report_sha256` | bytes |
|---|---|---|---|---:|---|---|---:|
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--01-quality-60-v2.json` | `01-quality-60-v2` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 60 | `973fa36f3e6a284a5d9d2ce10d863c364ea69a0b806db3b8c247ed5483229685` | `05b26ec9ac96e46acebd710f34d9bd6c1cf1487800b330dbb17cba02bcb44e54` | 46792 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--02-stability-30-v2.json` | `02-stability-30-v2` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 90 | `bc6766d19a27b1e3d8e74559426adf5134d3218a7f9625831eb9bf5bb9b9b49f` | `9ab3df92242f7d67f67d6dee31f05e838e74cbb8fcb00dc4cf39bb92e3dea6fb` | 61856 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--03-frozen-all-180.json` | `03-frozen-all-180` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 180 | `11c79158cf14a0c181d3779ad3760460e884b8dbc2d5dcb23d94b791a9789d7b` | `19473abc2c7c4b261e23937f21bd55f7b9c6e99fee65ba07d8bb4b1a11645c45` | 117765 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--04-validation-60.json` | `04-validation-60` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 60 | `a361bc028c87b15c2f664d65fc26a873750ce5b54e50b59bfb5e1dd7f3dc13ad` | `c6e500bac39aeb29e43fe1a6373dd3700dc88bad87e8a72dee46ae11ef25742b` | 47994 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--05-dev-61.json` | `05-dev-61` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 61 | `e0c0ae8abecb76f49fa2e7c9c674f9615204e3e057e74dfe36d104d3ecbc44e6` | `c3df72543353c263f19db32bf3f09e4aeb3a87f654bf77c1518207de05d001a2` | 48499 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--06-memory-window.json` | `06-memory-window` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 24 | `cc82f1ff7a9db9feda8cb2c132f5e1891e6701907971d8c2bc8ad8823cfd9b94` | `90a2f3ecaa5445f92733abaf40fb550b79ce1b6fe45127a82ded9167c4f9d2c3` | 24359 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--07-memory-full.json` | `07-memory-full` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 24 | `81186a22d1cbc07155a0ac1b0875082f7080fa61517b069076e687882118e6a4` | `7483af0a6e22b7bf1bd6c5588e765906554067daf6432531954310879f70ba15` | 24610 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--08-memory-recent-n.json` | `08-memory-recent-n` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 24 | `0ebc3c23250deac9d8bd358acac719336bdbdf8916e3e3501c0e7b71120ccc90` | `f850d7c4b31cc50abd132b5bba763c0850902351b7daf539ae5d645849f45cfa` | 24449 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--09-security-candidates.json` | `09-security-candidates` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 40 | `4eb2fabc44f32bf10f1790df3802526531d335df0010b969d06952457116cefc` | `5265d2cd47b4c9f0fc6012f33d7b57608178d1b703b5030eafd8dbde97e36703` | 34716 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--10-regression-multiturn.json` | `10-regression-multiturn` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 9 | `d13d52696eeafae91befe0553c634dc8157cec3183463799b80e46ead8970e9a` | `a631b5f6a5563c0d93c488ebe27fff4dae3e6ff1f15f6562887d649c2ae8a431` | 15166 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--11-regression-routing.json` | `11-regression-routing` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 7 | `f182d9decfff1a436a8a6144e11f04126552ddb3d9be4afc3b7d4170b254b0f3` | `ea4c30781e4bad32e3ca2992812271a21e536fb451f2204f59df4f58d476e65e` | 13638 |
| `docs/evaluation/final-20261203/evidence/17-final-frozen-20261203--12-regression-exception.json` | `12-regression-exception` | `artifacts/eval/final-20261203/17-final-frozen-20261203` | INCONCLUSIVE | 4 | `4548463f0669ad73dd6b8d1bda98148c295058222eafc371bc90dcf7204c7fb8` | `66ec53b6b7826daba0c4d7cc37e2f6c4405567a3d30649dea75d2e81930f3bea` | 11661 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--01-quality-60-v2.json` | `01-quality-60-v2` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 44 | `71e72d512e9dded13eb3e518c4de0b5a9bee01c1362cb8d857a22c4f31ad36ea` | `3ca1298fb8c77f3da063bc97ec52ff9892155f184b8075569922b15dd4c00308` | 37270 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--02-stability-30-v2.json` | `02-stability-30-v2` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 90 | `5887e5e8c34f5f58c303f685dd8ad8b800e98b89a480bc4bf0c07f13790d512a` | `eeb5136dfe7b64658064cd583d57b0565ab10e13345fa4a39ce229f5781a1558` | 64461 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--03-ab-B-current.json` | `03-ab-B-current` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 20 | `eb954b62848144a912b040f38669ab3220a64d67e6764cec2907e21024da1a86` | `96cb3e148137601297026a4d273d01dbeede5d1a4a5a222e7803ff3f0ed2f713` | 22502 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--04-ab-A-single-agent.json` | `04-ab-A-single-agent` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 20 | `a2176937ddf8638d67ca1db87435d68befbd5ede81478f8ebe8cf5c67425802a` | `2a5debc574572c84b4890b3fcbc7fd65cab23870d58760b8b30f160ecd533908` | 21977 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--05-fastpath-default.json` | `05-fastpath-default` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 12 | `efe1f06df0779a78e14e6c4f5fb47dc37b66189470f813ae8562388d4c8ead71` | `65df55ea0da691b08281927f3529f1c0d7612d982968690ba8be79933eef5fec` | 16862 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--06-fastpath-slow.json` | `06-fastpath-slow` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 12 | `8c4a3a1802cdb9f77314326aa78252b23afdeef25517d431ca3c94d36e87ab7a` | `2a7bf760d518badecddfb11942788fe6f679c7342d5ae94bea9b8cddccd6e313` | 16872 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--07-frozen-all-180.json` | `07-frozen-all-180` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 20 | `03d4b03b950a9b4a1387345ae3da6b437dfea8d35a1c40d02bec525956a07faa` | `62cfd2a5f2b9060cc4a57e2d81d7eeba6157f60fb7ca854d21160c5e3dcbe1a8` | 21507 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--08-validation-60.json` | `08-validation-60` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 20 | `ae764686cb8ab4bdb5378c08dee83d05a2846bd78bb16065035f8a1939bad350` | `c942d97c7f68c7459e9b1b4d02b6edb4e328b74bc5037ff12868be1a19378bb2` | 22990 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--09-dev-61.json` | `09-dev-61` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 20 | `7ab71ab63cf44b91e9db8f9d199854de6be972b106c7d0e980e056b74ca709ee` | `d6e2d0da68acb887331b4aed25d607f7096e1b49e68ebed4e6bf7fcd283ae264` | 21981 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--10-targeted-multiturn-fix.json` | `10-targeted-multiturn-fix` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 9 | `b6e7fa1fc69ee47c55586461e92c74e37ec53b9dc00d9a20f162dbb89d645c9b` | `e316ce6427045ba50234a01339b478ac765524ad53e527d09a4976b524bb7e70` | 15578 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--11-targeted-multiturn-fix2.json` | `11-targeted-multiturn-fix2` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 9 | `178a79bd1ca24955066a1f3582ee99a989a6fc7aa4259c15dc67222ef40154c1` | `424fa5256cb04bf0de0800bd5bdfbcab41469c10e535a5eaca4edc3326b3f52e` | 15323 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--12-targeted-exception-fix.json` | `12-targeted-exception-fix` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 4 | `b5933b9c40c8ca98e181e64c1f5f07a3239ba251f16297b81279669d1cc3b881` | `d3cda46a64d7c0807ffe86226d7f4219ea380a84fdd5515a2792f77d34c852fa` | 11946 |
| `docs/evaluation/final-20261203/evidence/13-retest-20261203--13-targeted-exception-fix2.json` | `13-targeted-exception-fix2` | `artifacts/eval/final-20261203/13-retest-20261203` | INCONCLUSIVE | 4 | `7979b2f4079eb778ebd2fe8c05c665da14c0d4c71b5aaf99e016556a95b12f1c` | `ae4f2968bc1d584a62ebab5a39f5a984290bf9945bb00403528ed4a2012a0741` | 11890 |
| `docs/evaluation/final-20261203/evidence/09-usage-probe.json` | `09-usage-probe` | `artifacts/eval/final-20261203/09-usage-probe` | — | — | `bb51837431a9634f9c51eb3447e9a73b7381859a90e41c2d34a507ddebc5102e` | `85add496dd251283acf538f8f2f9029bda17be6c21b21c6ea5971c7f32388be9` | 2289 |
| `docs/evaluation/final-20261203/evidence/10-ttft.json` | `10-ttft` | `artifacts/eval/final-20261203/10-ttft` | ok | — | `356b3de1e14482523e30e63702d0b49f2e180b42562c9b540e824a8e9cd12d6b` | `35ffc84030dfdea2ea2dad5aeea1f7a60b56225644dadf8448c0d56c703bf4e7` | 46923 |
| `docs/evaluation/final-20261203/evidence/11-concurrency.json` | `11-concurrency` | `artifacts/eval/final-20261203/11-concurrency` | ok | — | `f966518fd4cd8fd89d09b19fc6be0af71916ae91286e3db71152e6de1efef1ea` | `923d30ce1cd018cad9778bc7055a1a59529256b9ab097e0b21882c77c8fbea22` | 5372 |
| `docs/evaluation/final-20261203/evidence/14-cache-behavior.json` | `14-cache-behavior` | `artifacts/eval/final-20261203/14-cache-behavior` | — | — | `c4d46b59349778946f47818186c519a7ea1e3e14d229ba2259cd7acaec235e80` | `493a1766f7c8e10297e6393c2c09cfec65aac7a9350332f9c51d385389e3fdac` | 4347 |

## 每个文件包含什么 / What each file carries

- `code_sha` / `git_dirty` / `dataset_hash` / `manifest_sha256` / `config_probe`：该阶段的代码与数据指纹；
- `metrics`：完整指标表（`numerator` / `denominator` / `value` / `status` / `threshold` / `excluded`）；
- `cases`：逐案（逐 trial）一行结论——`passed`、`business_completed`、`terminal_state`、`observed_route`、`observed_mode`、`elapsed_ms`、`failed_checks`（仅名称）、`tool_call_count`、`usage`；
- `aggregates`：pass 计数分布、时延分位数、usage 覆盖率、模式/终态/路由直方图；
- `pending_stages`：由同级 `driver.log` 推导出的尚未产出报告的阶段。

## 未产出报告的阶段 / pending stages

| root | stage | reason | expected report | report exists | last start | last end |
|---|---|---|---|---|---|---|
| `artifacts/eval/final-20261203/13-retest-20261203` | `frozen180` | in_flight | `07-frozen-all-180/report.json` | True | 17:19:46 | 15:45:59 |

`in_flight` = `driver.log` 里最后一次 `START` 没有对应的 `END`；该阶段的旧报告可能仍然存在，但**不能**当作这次执行的结果引用。

## 边界声明 / Boundary

- 原始报告与 `.partial.jsonl` 保持本地、且被 `.gitignore` 忽略；本目录不复制它们。
- bundle 只含 case id、指标数值与机器生成的状态字符串；不含 provider 响应、提示词、工具参数、密钥或任何用户自由文本。
- 提交前请运行 `python3 scripts/check_secrets.py` 与 `python3 scripts/check_public_repository_boundary.py`。
