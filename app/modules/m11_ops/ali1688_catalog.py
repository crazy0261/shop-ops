"""1688 采购解决方案（买家自用版）能力目录。

数据来源：open.1688.com 公开的解决方案 API 与消息列表；能力口径随开放平台更新。
这里只描述接口能力，不保存任何账号、AppKey、AppSecret 或 AccessToken；
账号信息由每个人在本机 `.env` 里自行配置，未配置时页面显示「待补」。
"""

from __future__ import annotations

from .ali1688_workbench import WORKBENCH_SCENES, fields_for, meta_for

# 账号相关字段一律留空：填入自己的 AppKey 后，页面会从本机配置读取并打码展示。
APP_PROFILE = {
    "app_name": "1688 应用",
    "app_key": "",
    "scene": "买家对接",
    "app_status": "未配置",
    "solution": "采购解决方案（买家自用版）",
    "solution_version": "3.8",
    "solution_valid_from": "",
    "solution_valid_to": "",
    "traffic_limit": "待补",
    "traffic_used": 0,
    "authorized_users_max": 0,
    "authorized_users_current": 0,
    "account_name": "",
    "account_type": "",
    "account_role": "",
    "authorized_at": "",
    "verified_at": "",
    "source_url": "https://open.1688.com/",
    "solution_url": "https://open.1688.com/",
}

FAVORITES_BOUNDARY = {
    "available": False,
    "title": "收藏列表没有开放读取接口",
    "body": (
        "当前采购解决方案的 40 个 API 里没有“查询收藏列表”。"
        "收藏相关只有 alibaba.product.follow.crossborder / alibaba.product.unfollow.crossborder，"
        "它们是关注/取消关注动作，不能反向读取收藏夹。"
        "因此无法通过 API 一键同步 1688 收藏；现有「同步收藏」只能导入本地快照 JSON。"
    ),
}

APIS = [
    # 供应商与关系
    {"name": "alibaba.search.relation.supply", "namespace": "com.alibaba.search", "title": "推荐搜索跟采购商有关的供应商列表", "category": "供应商与关系", "kind": "read", "description": "按采购关系推荐供应商，用于找货源和供应商池。", "template": {"keyword": "收纳盒"}},
    {"name": "alibaba.member.getRelationUserInfo", "namespace": "com.alibaba.trade", "title": "获取已购买过的商家信息", "category": "供应商与关系", "kind": "read", "description": "查询授权买家已经购买过的商家，用于复购和供应商档案。", "template": {}},
    {"name": "alibaba.trade.OpQueryMarketingMixConfig", "namespace": "com.alibaba.trade", "title": "查询卖家混批设置", "category": "供应商与关系", "kind": "read", "description": "查询卖家的混批规则，辅助计算起订量和拿货门槛。", "template": {}},

    # 商品与选品
    {"name": "alibaba.product.follow.crossborder", "namespace": "com.alibaba.product", "title": "关注商品", "category": "商品与选品", "kind": "write", "description": "把指定商品加入关注；只增加关注关系，不读取收藏列表。", "template": {"productId": "填写商品ID"}, "risk": "会改变 1688 账号的关注关系，必须人工确认。"},
    {"name": "alibaba.product.unfollow.crossborder", "namespace": "com.alibaba.product", "title": "解除关注商品", "category": "商品与选品", "kind": "write", "description": "取消指定商品的关注关系。", "template": {"productId": "填写商品ID"}, "risk": "会改变 1688 账号的关注关系，必须人工确认。"},
    {"name": "alibaba.product.simple.get", "namespace": "com.alibaba.product", "title": "获取已购买过商家的商品简单信息", "category": "商品与选品", "kind": "read", "description": "批量读取已购商家的商品摘要，用于复购选品。", "template": {}},
    {"name": "product.keywords.search", "namespace": "com.alibaba.fenxiao", "title": "国内分销词搜", "category": "商品与选品", "kind": "read", "description": "1688 官方关键词搜索；当前已接入找货源页。", "template": {"param": {"keywords": "收纳盒", "pageNum": "1", "pageSize": "20"}}},
    {"name": "alibaba.fenxiao.buyer.outproduct.relation.add", "namespace": "com.alibaba.fenxiao", "title": "添加分销商品关系(买家)", "category": "商品与选品", "kind": "write", "description": "把商品加入买家的分销商品关系。", "template": {}, "risk": "会建立分销关系，必须人工确认。"},
    {"name": "open.agent.deepSearch", "namespace": "com.alibaba.ai", "title": "深度找agent", "category": "商品与选品", "kind": "read", "description": "用 1688 的深度找货 agent 做选品搜索。", "template": {"keyword": "收纳盒"}},

    # 收货地址与下单
    {"name": "alibaba.trade.receiveAddress.get", "namespace": "com.alibaba.trade", "title": "买家获取保存的收货地址信息列表", "category": "收货地址与下单", "kind": "read", "description": "读取买家保存的收货地址，用于下单预览前核对地址。", "template": {}},
    {"name": "alibaba.createOrder.preview", "namespace": "com.alibaba.trade", "title": "创建订单前预览数据接口", "category": "收货地址与下单", "kind": "write", "description": "在下单前生成订单预览，不创建正式订单。", "template": {}, "risk": "会生成下单预览，可能占用库存/价格快照；必须人工确认。"},
    {"name": "alibaba.trade.fastCreateOrder", "namespace": "com.alibaba.trade", "title": "快速创建1688订单（推荐使用）", "category": "收货地址与下单", "kind": "write", "description": "创建 1688 采购订单。", "template": {}, "risk": "真实下单动作；必须人工确认，未付款不自动支付。"},
    {"name": "alibaba.alipay.url.get", "namespace": "com.alibaba.trade", "title": "批量获取订单的支付链接", "category": "收货地址与下单", "kind": "write", "description": "获取订单的支付宝支付链接。", "template": {}, "risk": "涉及资金支付链接；必须人工确认，绝不自动打开或支付。"},
    {"name": "alibaba.trade.cancel", "namespace": "com.alibaba.trade", "title": "取消交易", "category": "收货地址与下单", "kind": "write", "description": "取消指定交易订单。", "template": {}, "risk": "会取消真实订单；必须人工确认。"},
    {"name": "alibaba.trade.get.buyerView", "namespace": "com.alibaba.trade", "title": "订单详情查看(买家视角)", "category": "收货地址与下单", "kind": "read", "description": "按订单号读取买家视角订单详情。", "template": {"orderId": "填写订单ID"}},
    {"name": "alibaba.trade.getBuyerOrderList", "namespace": "com.alibaba.trade", "title": "订单列表查看(买家视角)", "category": "收货地址与下单", "kind": "read", "description": "分页读取买家订单列表；支持状态、时间、卖家过滤。", "template": {"page": 1, "pageSize": 20}},
    {"name": "alibaba.order.memoAdd", "namespace": "com.alibaba.trade", "title": "修改订单备忘", "category": "收货地址与下单", "kind": "write", "description": "给订单追加买家备忘。", "template": {}, "risk": "会写入真实订单备注；必须人工确认。"},
    {"name": "alibaba.trade.payWay.query", "namespace": "com.alibaba.trade", "title": "查询订单可以支持的支付渠道", "category": "收货地址与下单", "kind": "read", "description": "查询指定订单可用支付方式。", "template": {"orderId": "填写订单ID"}},
    {"name": "alibaba.trade.pay.protocolPay.isopen", "namespace": "com.alibaba.trade", "title": "查询是否开通代扣协议", "category": "收货地址与下单", "kind": "read", "description": "检查账号是否开通代扣协议。", "template": {}},
    {"name": "alibaba.trade.pay.protocolPay.preparePay", "namespace": "com.alibaba.trade", "title": "发起免密支付", "category": "收货地址与下单", "kind": "write", "description": "发起协议代扣/免密支付。", "template": {}, "risk": "涉及真实扣款；必须人工确认，绝不自动执行。"},
    {"name": "alibaba.trade.addFeedback", "namespace": "com.alibaba.trade", "title": "买家补充订单留言接口", "category": "收货地址与下单", "kind": "write", "description": "在订单上补充买家留言。", "template": {}, "risk": "会修改订单沟通信息；必须人工确认。"},
    {"name": "trade.receivegoods.confirm", "namespace": "com.alibaba.trade", "title": "买家确认收货", "category": "收货地址与下单", "kind": "write", "description": "确认订单已收货。", "template": {}, "risk": "会触发真实交易状态变化；必须人工确认。"},
    {"name": "repurchase.contract.get", "namespace": "com.alibaba.trade", "title": "复购合约查询", "category": "收货地址与下单", "kind": "read", "description": "查询复购合约，辅助长期采购计划。", "template": {}},

    # 物流
    {"name": "alibaba.trade.getLogisticsInfos.buyerView", "namespace": "com.alibaba.logistics", "title": "获取交易订单的物流信息(买家视角)", "category": "物流", "kind": "read", "description": "读取订单的物流基础信息。", "template": {"orderId": "填写订单ID"}},
    {"name": "alibaba.trade.getLogisticsTraceInfo.buyerView", "namespace": "com.alibaba.logistics", "title": "获取交易订单的物流跟踪信息(买家视角)", "category": "物流", "kind": "read", "description": "读取订单物流轨迹。", "template": {"orderId": "填写订单ID"}},
    {"name": "alibaba.logistics.OpQueryLogisticCompanyList.offline", "namespace": "com.alibaba.logistics", "title": "物流公司列表-自联物流", "category": "物流", "kind": "read", "description": "查询自联物流可用物流公司。", "template": {}},

    # 退款售后
    {"name": "alibaba.trade.getRefundReasonList", "namespace": "com.alibaba.trade", "title": "查询退款退货原因（用于创建退款退货）", "category": "退款售后", "kind": "read", "description": "读取退款/退货原因选项。", "template": {}},
    {"name": "alibaba.trade.uploadRefundVoucher", "namespace": "com.alibaba.trade", "title": "上传退款退货凭证", "category": "退款售后", "kind": "write", "description": "上传退款/退货凭证文件。", "template": {}, "risk": "凭证上传需要文件；必须人工确认。"},
    {"name": "alibaba.trade.createRefund", "namespace": "com.alibaba.trade", "title": "创建退款退货申请", "category": "退款售后", "kind": "write", "description": "创建退款/退货申请。", "template": {}, "risk": "会发起真实退款；必须人工确认。"},
    {"name": "alibaba.trade.refund.buyer.queryOrderRefundList", "namespace": "com.alibaba.trade", "title": "查询退款单列表(买家视角)", "category": "退款售后", "kind": "read", "description": "分页查询买家退款单。", "template": {"page": 1, "pageSize": 20}},
    {"name": "alibaba.trade.refund.OpQueryBatchRefundByOrderIdAndStatus", "namespace": "com.alibaba.trade", "title": "查询退款单详情-根据订单ID", "category": "退款售后", "kind": "read", "description": "按订单 ID 和状态查询退款单。", "template": {"orderId": "填写订单ID"}},
    {"name": "alibaba.trade.refund.OpQueryOrderRefund", "namespace": "com.alibaba.trade", "title": "查询退款单详情-根据退款单ID", "category": "退款售后", "kind": "read", "description": "按退款单 ID 查询退款详情。", "template": {"refundId": "填写退款单ID"}},
    {"name": "alibaba.trade.refund.OpQueryOrderRefundOperationList", "namespace": "com.alibaba.trade", "title": "退款单操作记录列表", "category": "退款售后", "kind": "read", "description": "读取退款单的操作记录。", "template": {"refundId": "填写退款单ID"}},
    {"name": "alibaba.trade.refund.returnGoods", "namespace": "com.alibaba.trade", "title": "买家提交退款货信息", "category": "退款售后", "kind": "write", "description": "提交退货物流信息。", "template": {}, "risk": "会推进真实退货流程；必须人工确认。"},
    {"name": "alibaba.trade.getMaxRefundFee", "namespace": "com.alibaba.trade", "title": "申请退款时查询最大可退费用", "category": "退款售后", "kind": "read", "description": "查询订单当前最大可退金额。", "template": {"orderId": "填写订单ID"}},

    # 换供与监控
    {"name": "open.agent.supplyChange", "namespace": "com.alibaba.ai", "title": "换供agent", "category": "换供与监控", "kind": "write", "description": "发起换供 agent 处理。", "template": {}, "risk": "会触发换供流程；必须人工确认。"},
    {"name": "open.agent.supplyChangeDataFeedback", "namespace": "com.alibaba.ai", "title": "换供agent数据回流", "category": "换供与监控", "kind": "write", "description": "把换供结果回流给 1688 agent。", "template": {}, "risk": "会提交业务反馈；必须人工确认。"},
    {"name": "fenxiao.supply.addMonitorProduct", "namespace": "com.alibaba.fenxiao", "title": "分销换供添加商品监控", "category": "换供与监控", "kind": "write", "description": "添加需要监控换供的商品。", "template": {}, "risk": "会新增监控任务；必须人工确认。"},
    {"name": "fenxiao.supply.deleteMonitorProduct", "namespace": "com.alibaba.fenxiao", "title": "分销换供删除商品监控", "category": "换供与监控", "kind": "write", "description": "删除商品监控任务。", "template": {}, "risk": "会删除监控任务；必须人工确认。"},
    {"name": "fenxiao.supply.queryMonitorProductList", "namespace": "com.alibaba.fenxiao", "title": "分销换供查询监控商品列表", "category": "换供与监控", "kind": "read", "description": "查询当前换供监控商品。", "template": {}},
]

MESSAGES = [
    {"name": "ORDER_BUYER_VIEW_BUYER_MAKE", "category": "订单", "title": "1688创建订单（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_MODIFY_MEMO", "category": "订单", "title": "1688订单备注修改（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_BUYER_CLOSE", "category": "订单", "title": "1688买家关闭订单（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_BOPS_CLOSE", "category": "订单", "title": "1688运营后台关闭订单（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_PRICE_MODIFY", "category": "订单", "title": "1688修改订单价格（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_SUCCESS", "category": "订单", "title": "1688交易成功（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ANNOUNCE_SENDGOODS", "category": "订单", "title": "1688订单发货（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_BUYER_REFUND_IN_SALES", "category": "订单", "title": "1688订单售中退款（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_SELLER_CLOSE", "category": "订单", "title": "1688卖家关闭订单（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_PART_PART_SENDGOODS", "category": "订单", "title": "1688订单部分发货（买家视角）"},
    {"name": "ORDER_BATCH_PAY", "category": "订单", "title": "1688订单批量支付状态同步消息"},
    {"name": "ORDER_BUYER_VIEW_ORDER_PAY", "category": "订单", "title": "1688交易付款（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_REFUND_AFTER_SALES", "category": "订单", "title": "1688订单售后退款（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_COMFIRM_RECEIVEGOODS", "category": "订单", "title": "1688订单确认收货（买家视角）"},
    {"name": "ORDER_BUYER_VIEW_ORDER_STEP_PAY", "category": "订单", "title": "1688订单阶段付款（买家视角）"},
    {"name": "PRODUCT_PRODUCT_INVENTORY_CHANGE", "category": "商品", "title": "1688商品库存变更消息（关系用户视角）"},
    {"name": "PRODUCT_RELATION_VIEW_PRODUCT_DELETE", "category": "商品", "title": "1688产品删除（关系用户视角）"},
    {"name": "PRODUCT_RELATION_VIEW_PRODUCT_EXPIRE", "category": "商品", "title": "1688产品下架（关系用户视角）"},
    {"name": "PRODUCT_RELATION_VIEW_PRODUCT_REPOST", "category": "商品", "title": "1688产品上架（关系用户视角）"},
    {"name": "PRODUCT_RELATION_VIEW_PRODUCT_NEW_OR_MODIFY", "category": "商品", "title": "1688产品新增或修改（关系用户视角）"},
    {"name": "LOGISTICS_BUYER_VIEW_TRACE", "category": "物流", "title": "物流单状态变更（买家视角）"},
    {"name": "LOGISTICS_MAIL_NO_CHANGE", "category": "物流", "title": "物流单号修改消息"},
    {"name": "AGENT_SUPPLY_CHANGE_RECOMMEND", "category": "换供", "title": "换供智能推荐消息"},
]


def _doc_url(namespace: str, name: str) -> str:
    return f"https://open.1688.com/api/apidocdetail.htm?id={namespace}:{name}-1"


def catalog() -> dict:
    apis = []
    for item in APIS:
        row = dict(item)
        row["doc_url"] = _doc_url(row["namespace"], row["name"])
        row["method"] = "POST"
        row["confirm_required"] = row["kind"] == "write"
        row["status"] = "方案已授权 · 查询" if row["kind"] == "read" else "方案已授权 · 写操作"
        row.update(meta_for(row["name"]))
        row["fields"] = fields_for(row["name"])
        apis.append(row)
    read_count = sum(1 for row in apis if row["kind"] == "read")
    write_count = sum(1 for row in apis if row["kind"] == "write")
    groups = []
    for category in ["供应商与关系", "商品与选品", "收货地址与下单", "物流", "退款售后", "换供与监控"]:
        items = [row for row in apis if row["category"] == category]
        groups.append({
            "name": category,
            "count": len(items),
            "read": sum(1 for row in items if row["kind"] == "read"),
            "write": sum(1 for row in items if row["kind"] == "write"),
            "items": items,
        })
    by_name = {row["name"]: row for row in apis}
    scenes = []
    for scene in WORKBENCH_SCENES:
        scene_groups = []
        scene_ops = 0
        for group in scene["groups"]:
            ops = []
            for op in group["ops"]:
                row = by_name.get(op["api"])
                if not row:
                    continue
                merged = {
                    **op,
                    "title": row["title"],
                    "kind": row["kind"],
                    "namespace": row["namespace"],
                    "description": row.get("description"),
                    "risk": row.get("risk"),
                    "doc_url": row["doc_url"],
                    "method": row.get("method"),
                    "param_root": row.get("param_root"),
                    "builder": row.get("builder"),
                    "requires_file": bool(row.get("requires_file")),
                    "list_split": bool(row.get("list_split")),
                    "template": row.get("template") or {},
                    "fields": row.get("fields") or [],
                }
                ops.append(merged)
                scene_ops += 1
            if ops:
                scene_groups.append({**group, "ops": ops, "count": len(ops)})
        scenes.append({**scene, "groups": scene_groups, "count": scene_ops})
    return {
        "account": {key: APP_PROFILE[key] for key in [
            "app_name", "app_key", "scene", "app_status", "solution",
            "solution_version", "solution_valid_from", "solution_valid_to",
            "traffic_limit", "traffic_used", "authorized_users_max",
            "authorized_users_current", "account_name", "account_type",
            "account_role", "authorized_at", "verified_at", "source_url", "solution_url",
        ]},
        "summary": {
            "total": len(apis),
            "read": read_count,
            "write": write_count,
            "messages": len(MESSAGES),
            "groups": len(groups),
            "scenes": len(scenes),
        },
        "groups": groups,
        "workbench": scenes,
        "messages": MESSAGES,
        "favorites": FAVORITES_BOUNDARY,
        "boundary": {
            "read_only_default": False,
            "write_confirmation_required": True,
            "note": "40 个接口都可在本页发起调用；其中 18 个写操作必须每次人工确认，绝不自动下单、支付、退款或改收货地址。逐个接口的实际权限与参数以 1688 返回为准。",
        },
    }
