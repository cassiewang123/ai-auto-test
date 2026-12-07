# SWGD-PARAM 接口自动化测试报告

## 1. 测试结论

- 测试日期：2026-12-07
- 测试对象：`swgd-paradb` 参数库服务
- 接口来源：AIRETEST 数据库中的 `api_groups` / `test_cases`
- 用例总数：125
- 执行结果：**101 通过，2 失败，22 跳过，0 未覆盖**
- 总耗时：76.182 秒
- 源码基线：`swgd-imap-param-center` 的 `origin/dev-latest`，提交 `9639307`（2026-11-30）
- 数据库：`SWGDPARA_NEW` 达梦库，MongoDB `xtw_swgd`
- 测试数据：运行时 `AITEST_*` / `AT*` 前缀数据，测试结束后已清理

本轮使用独立临时达梦码表、临时字段元数据、临时版本和 Mongo 自定义查询配置，执行了查询、增删改、导出、二进制下载、异常校验和数据库结果校验。邮件、外部推送、全量发布、上游拉取、全量重建等具有真实外部副作用的接口未触发。

## 2. 分组结果

| 分组 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|
| 1. 码表、版本与单表发布 | 11 | 0 | 2 |
| 2. 表 / 字段 / 映射元数据 | 11 | 0 | 0 |
| 3. 数据导入与导出 | 4 | 1 | 7 |
| 4. 更新推送 | 8 | 1 | 6 |
| 5. 企业参数 | 8 | 0 | 1 |
| 6. 系统运维 / 日志 / 配置 / 自定义查询 | 13 | 0 | 2 |
| 7. 便捷库（企业商品库） | 4 | 0 | 0 |
| 8. RECP 关税优惠 | 3 | 0 | 0 |
| 9. 对外公共查询 v1（推荐） | 12 | 0 | 1 |
| 10. 对外公共查询 v2（裸表查询） | 3 | 0 | 1 |
| 11. 旧版公共元数据接口 | 7 | 0 | 0 |
| 12. 老参数（报关 / 报检） | 10 | 0 | 0 |
| 13. 测试与其他 | 7 | 0 | 2 |

## 3. 失败项

### 3.1 `/api/import/jsonBody` 路由不存在

- 用例：`POST /api/import/jsonBody - JSON 字符串导入`
- 实际结果：HTTP 404 `Not Found`
- 代码核对：`ImportController.java` 中不存在 `jsonBody` 映射，JSON body 导入实际复用 `POST /api/import/json`，通过 `Content-Type: application/json` 区分
- 判断：用例/接口清单与服务实现不一致，需要修正用例路径或恢复兼容路由

### 3.2 `/api/pushLog/query` 历史状态值解析失败

- 用例：`POST /api/pushLog/query - 推送日志分页查询`
- 实际结果：HTTP 200，`flag=F`，`code=100`
- 错误：`For input string: "0.0"`
- 数据核对：`T_PUSH_LOG.STATUS` 为 `NUMBER`，历史记录中存在 `0.0` 形式的值；Java 实体按 `Integer` 解析失败
- 判断：达梦迁移后的历史数据类型/精度与 Java 映射不一致，应清理状态值或改为兼容数值解析

## 4. 额外发现

`POST /v2/public/query` 的 `type=SWGD`（Mongo 缓存）分支通过；不带 `type=SWGD` 的达梦数据库分支返回：

```text
java.math.BigInteger cannot be cast to java.math.BigDecimal
```

该问题不改变原始 `v2/public/query` 用例（原用例使用 `type=SWGD`）的通过状态，但会影响裸表查询能力。

## 5. 跳过项

以下 22 项未执行成功路径：

- 真实发布/外部推送：`codeTable/release`、`codeTable/releaseTable`、v1/v2 `public/pull`、`push/sendEmail`、`push/updateFileCheckParam`、`push/updateSWGDIMAPParam`
- 上游或 Kafka 联调：`test/test`、`import/pull`、`import/pull/data`、`import/pullAll`
- 大资源操作：`export/swgdClientZip`、`push/excelReport`、GET/POST `push/updateCImportTaxRate`、`test/test3`
- 全量同步/破坏性操作：`companyParam/sync`、`system/resetId`
- 会产生远端常驻文件：`system/upload`
- 共享系统停留在 `IMPORT`：`import/excel`、`import/json`，以及依赖其记录的 `importFile/reset`
- `importFile/reset`：因导入成功场景被跳过，未生成测试记录

其中大型导出曾实际触发一次 120 秒超时，并导致共享服务短时不可用，因此后续轮次不再执行。

## 6. 数据与清理

已验证以下测试资源均无残留：

- `T_TABLE` 中 `AITEST_SWGD_*`
- `T_VERSION` 中 `AITEST.*`
- `COMPANY_PARAM_USER` 中 `AITEST*`
- `T_WINX_PARA_USERBODY1_01` 中 `AITEST*`
- `T_PUSH_USER` 中 `AITEST*`
- Mongo `T_CUSTOM_QUERY` 中 `uri contains aitest_`
- 临时自定义查询、字段映射和导入记录

数据库密码没有写入报告、脚本或 Git 跟踪文件。

## 7. 逐条测试明细

逐条请求数据、通过用例、失败详情、跳过原因及分组统计见
`SWGD-PARAM-接口测试明细.xlsx`。工作簿包含 8 个页签：

- 概览
- 全部用例（125 条）
- 通过用例（101 条）
- 失败详情（2 条）
- 额外发现
- 跳过清单（22 条）
- 分组统计
- 测试数据集

## 8. 复现方式

```powershell
# 先填写本机、且已被 .gitignore 排除的 .env.integration.local
python scripts\swgd_param_integration_test.py --allow-writes --timeout 90
```

脚本默认将原始结果写入系统临时目录的 `swgd-param-live-report.json`；可用 `--output` 指定其他路径。该文件包含运行环境与响应摘要，不应提交到公共仓库。
