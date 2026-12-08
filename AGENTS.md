# 项目开发规则

## Git 提交与推送

- 每完成一个独立需求、缺陷修复或重构任务，都必须先完成相应验证，再提交到本地 Git，并立即推送到当前分支对应的远程仓库。
- 每个提交只包含当前需求相关的代码、脚本、配置和文档，不得混入其他未完成或无关改动。
- 提交前必须检查 `git status`、`git diff` 和测试结果，避免提交构建产物、本地配置、日志、缓存、数据库文件或敏感信息。
- 使用清晰、可追踪的提交说明；不同需求应分别提交，禁止将多个无关需求合并为一个提交。
- 推送失败时必须保留本地提交并明确报告原因，不得将任务标记为已完成或声称已经推送成功。

## 测试环境配置

「自动造数测试」按所选**数据库环境**取库、「接口环境」发请求。两棵树的网关
统一为 `http://192.168.120.82:9002/swgdimapgateway`，各模块环境需指向自己的库与
base_url，选错环境会导致分析不到表或请求全部 404。

### 数据库环境（含 db_config）

| 环境名称 | 模块 | 达梦库 | 主机:端口 | 登录用户 |
|---|---|---|---|---|
| `SWGD-PARAM 达梦测试库` | swgd-paradb（参数库） | `SWGDPARA_NEW` | 192.168.130.26:32141 | `SWGDPARA_NEW` |
| `SWGDIMAP_COMPONET` | swgd-imap-component | `SWGDIMAP_COMPONET` | 192.168.130.32:32141 | `SWGDIMAP_COMPONET` |
| `swgd-custom-phandbook测试库` | swgd-custom-phandbook | `SWGDIMAP_HANDBOOK` | 192.168.130.32:32141 | `SWGDIMAP_HANDBOOK` |

### 接口环境（不含 db_config）

| 环境名称 | base_url | 关键变量 |
|---|---|---|
| `SWGD-PARAM 接口测试环境` | `…/direct/swgd-paradb` | `epToken`（平台全局变量） |
| `SWGD-CUSTOM-PHANDBOOK 接口` | `…/swgdimapgateway` | `baseUrl`、`epToken` |

`SWGD-CUSTOM-PHANDBOOK 接口` 必须显式配置 `baseUrl=http://192.168.120.82:9002/swgdimapgateway/swgd-custom-phandbook`，
否则会回落到环境 `base_url` 导致模块路径错误。

### 源码路径

| 模块 | 源码目录 |
|---|---|
| swgd-imap-param-center | `E:\easipass\项目\综合服务平台\swgd-imap-param-center` |
| swgd-custom-phandbook | `E:\easipass\项目\综合服务平台\swgd-custom\swgd-custom-phandbook` |
| swgd-custom-bondInvt | `E:\easipass\项目\综合服务平台\swgd-custom\swgd-custom-bondInvt` |
| swgd-custom-pbook | `E:\easipass\项目\综合服务平台\swgd-custom\swgd-custom-pbook` |
| swgd-custom-qualification | `E:\easipass\项目\综合服务平台\swgd-custom\swgd-custom-qualification` |

换模块测试时先点「分析数据」，确认库表数 > 0、接口「关联表」有值后再执行。

### 凭据与安全

- 数据库密码由平台以 AES-GCM 加密存于 `environments.db_config`；`epToken` 存于环境变量表。
- 禁止把密码、令牌、`.env*` 本地文件的明文写入代码、提交说明、截图或对话。
- 本地连接凭据放在已被 `.gitignore` 忽略的 `.env.integration.local`，仓库只保留 `.env.integration.local.example` 形式的占位模板。
- 环境编辑弹窗的「测试连接」会用当前参数实际连库，便于保存前发现问题。
