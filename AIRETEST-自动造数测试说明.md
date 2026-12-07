# AIRETEST 自动造数测试

## 入口

左侧菜单：`API 测试 -> 自动造数测试`

页面：`/auto-test`

## 使用流程

1. 选择项目（可选）和接口分组。
2. 填写被测模块源码目录。
3. 选择数据库环境和接口环境。
4. 设置最多执行接口数。
5. 点击“分析数据”，检查接口、关联表、自动生成数据和跳过原因。
6. 点击“开始测试”，后台执行并在运行记录和详情抽屉中查看结果。
7. 运行完成后导出 Excel，包含汇总报告和逐接口明细。

## 数据生成来源

- 源码：Spring Controller、FastAPI 路由、JPA/MyBatis 表名和字段名。
- 数据库：表、字段、主键及少量非敏感样例值，支持 SQLite、MySQL、PostgreSQL、Oracle、达梦和 MongoDB。
- 用例：接口路径、参数、请求体中的 `{{variable}}` 占位符。
- 环境：全局变量、工作空间变量、接口环境变量和基础 URL。

生成优先级：

1. 环境变量
2. 数据库中同名字段样例
3. 根据字段名和类型生成安全测试值

## 安全边界

- 默认只执行查询类接口。
- `save/create/update/delete/import/export/release/push/upload/reset/sync/execute/pull` 等写操作默认标为跳过。
- 只有打开“执行写接口”后才会真实调用写接口。
- 报告保存前会对 Token、密码、Cookie 等字段脱敏。
- 数据库密码使用平台现有的 AES-GCM 加密方式保存。
- 当前实现不直接向目标数据库插入测试记录，而是生成请求数据并验证数据库断言，避免通用清理逻辑误删业务数据。

## API

- `POST /api/v1/auto-test/analyze`：只读分析，返回源码、数据库和逐接口数据计划。
- `POST /api/v1/auto-test/runs`：创建后台运行。
- `GET /api/v1/auto-test/runs`：运行记录。
- `GET /api/v1/auto-test/runs/{id}`：运行详情和逐接口结果。
- `GET /api/v1/auto-test/runs/{id}/export`：导出 Excel 报告。
- `DELETE /api/v1/auto-test/runs/{id}`：删除已结束运行。

## 当前限制

- 源码扫描以静态规则为主，不执行被测模块代码。
- 一次运行选择一个数据库环境。
- 没有自动清理契约的写接口，建议保持“执行写接口”关闭。
- 运行记录通过 FastAPI 后台任务执行，服务重启后不会自动恢复排队中的任务。
