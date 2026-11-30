"""W5 选品评分（G2）：成本模型 + 三维打分 + 批量排名。

放在 m2_product 的 selection 子包里，避免与 G1 的档案 CRUD 抢顶层文件；
只读 products / product_fields / media_assets，写自己的 m2_ 前缀表。
"""
