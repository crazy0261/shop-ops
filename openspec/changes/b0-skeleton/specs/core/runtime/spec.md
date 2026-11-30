# Spec Delta

## Purpose

用同一份代码与同一份环境配置启动 api、worker、scheduler 三个进程，作为后续所有域任务的运行底座。

## ADDED Requirements

### Requirement: 从环境读取配置

系统 SHALL 从 `server/.env` 与环境变量读取 `APP_DB_DSN`、`APP_MASTER_KEY`、`APP_SESSION_TTL_HOURS`；会话时长缺省为 12，并能在启动时打印出来。

#### Scenario: 配置齐全

- **WHEN** `server/.env` 含有效 `APP_DB_DSN`、`APP_MASTER_KEY`，且未显式设置会话时长
- **THEN** `make config-check` 输出 `12`，并成功执行 `select 1` 连接数据库

#### Scenario: 缺少必填配置

- **WHEN** 缺少 `APP_DB_DSN` 或 `APP_MASTER_KEY` 时启动任一进程
- **THEN** 进程以非零码退出，错误信息包含缺失的键名与 `config.missing`
- **THEN** 不尝试用 0、空串或内置默认值顶替缺失的数据库连接与主密钥

### Requirement: 三个进程可同时启动

系统 SHALL 提供 `make dev`，同时启动 api、worker、scheduler 三个进程，且三者都不在 5 秒内退出。

#### Scenario: 一条命令起全套

- **WHEN** 执行 `make dev`
- **THEN** 输出中可分别看到 `api`、`worker`、`scheduler` 三个角色的启动日志
- **THEN** 5 秒后三个进程仍存活；api 在 8000 端口响应，worker 与 scheduler 不监听 HTTP 端口
- **THEN** api 的 `GET /api/v1/core/session` 在无会话时返回 401，证明服务已就绪

#### Scenario: 单角色启动

- **WHEN** 分别执行 `make api`、`make worker`、`make scheduler`
- **THEN** 每次只启动对应角色，不连带启动另外两个角色

### Requirement: 三进程共用一套代码与数据库

系统 SHALL 让 api、worker、scheduler 从同一 `server/` 代码与同一 `APP_DB_DSN` 启动，不复制配置、不各自建库。

#### Scenario: 连接同一数据库

- **WHEN** 三个进程启动后查看各自连接串与迁移版本
- **THEN** 三者指向同一个数据库，迁移版本一致

#### Scenario: 旧系统不被改写

- **WHEN** B0 完成后检查版本库
- **THEN** `app/` 目录没有新增或修改的文件，新代码只落在 `server/`、`web/` 与根级构建文件
