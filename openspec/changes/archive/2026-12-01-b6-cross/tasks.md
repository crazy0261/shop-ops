# Tasks

## 1. 事件与审计

- [x] 1.1 事件与业务同事务；失败无残留；事件只追加；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b6c_events.py -q`
- [x] 1.2 审计四要素、不记值；验证：同上

## 2. 队列执行器

- [x] 2.1 租约领取 + SKIP LOCKED；心跳 1/3；三次丢失判失联；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b6c_queue.py -q`
- [x] 2.2 回收 ≤3 进死信；指数退避；尝试与回收分开计数；验证：同上
- [x] 2.3 发布任务不重试；重启置中断；验证：同上

## 3. 调度

- [x] 3.1 30 秒扫描、09:00 日报、启动回填与回收；全部幂等；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b6c_scheduler.py -q`
- [x] 3.2 同计划同版本只入队一次；同店同日只有一份日报；验证：同上

## 4. 文件与加密

- [x] 4.1 指纹去重、流式下载；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b6c_files.py -q`
- [x] 4.2 主密钥缺失拒绝启动；密文入库、掩码后端生成、读取审计；验证：同上

## 5. 任务中心 tasks.html

- [x] 5.1 六态列表、三类缺口、重排、无调试入口 1:1；验证：`cd web && npx playwright test tests/b6c-pages.spec.ts`
- [x] 5.2 页面引用原型壳层与 `:root`；验证：同上

## 6. 全量收口核对

- [x] 6.1 表数 / 接口数 / 归档清单三项对账；验证：`cd server && ../.venv/bin/python -m pytest tests/test_b6c_closeout.py -q`
- [x] 6.2 AC-01~AC-17 逐条验收，B0 覆盖项标注；`openspec validate b6-cross --strict` 通过
