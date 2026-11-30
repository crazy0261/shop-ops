"""底座核心：只有 W1/W2 维护，其它包只读。

模块清单：workspace（工作区）· db（SQLite）· events（审计）· llm（模型网关）· guard（合规闸门）· errors（错误）
配置实现在 app/config.py，core/config.py 只是转发入口。
"""
