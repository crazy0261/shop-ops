"""1688 采购操作台的业务场景配置。

这里把“接口清单”翻译成用户能直接操作的场景卡片；字段名来自官方接口文档，
没有确认过的接口不强行编参数，前端会降级到高级 JSON 入口。
"""

from __future__ import annotations

WORKBENCH_SCENES = [
    {
        "id": "supplier",
        "name": "供应商",
        "icon": "供",
        "intro": "先找能供货的商家，再看已经合作过的商家和混批规则，减少下单时起订量不够。",
        "groups": [
            {
                "name": "找供应商",
                "desc": "输入品类词，看看 1688 推荐哪些能供货的商家，直接看公司和关系说明。",
                "ops": [
                    {"api": "alibaba.search.relation.supply", "label": "按关键词找供应商", "brief": "输入品类词，看看 1688 推荐哪些能供货的商家。", "cta": "查找供应商"},
                ],
            },
            {
                "name": "已有关系",
                "desc": "查已经买过的商家和他们的混批规则，适合复购前核对。",
                "ops": [
                    {"api": "alibaba.member.getRelationUserInfo", "label": "查看已购商家", "brief": "把买过的商家找出来，方便复购和整理供应商名单。", "cta": "查看已购商家"},
                    {"api": "alibaba.trade.OpQueryMarketingMixConfig", "label": "查卖家混批规则", "brief": "看卖家最少买多少才能享受混批价，避免下单时才发现不够。", "cta": "查询混批规则"},
                ],
            },
        ],
    },
    {
        "id": "product",
        "name": "商品与关注",
        "icon": "选",
        "intro": "搜商品、深度找货、看已购商品；也能关注商品、添加分销关系。",
        "groups": [
            {
                "name": "找货与看货",
                "desc": "先找商品，再决定要不要关注或建立分销关系。",
                "ops": [
                    {"api": "product.keywords.search", "label": "关键词搜商品", "brief": "按关键词找 1688 商品，先看价格、起订量和供应商。", "cta": "搜索商品"},
                    {"api": "open.agent.deepSearch", "label": "深度找货", "brief": "让 1688 帮你按关键词再深挖一批货源。", "cta": "开始深度找货"},
                    {"api": "alibaba.product.simple.get", "label": "看已购商家的商品", "brief": "把买过的商家的商品找出来，适合复购。", "cta": "查看商品"},
                ],
            },
            {
                "name": "关注与分销",
                "desc": "这些操作会改你 1688 账号里的关注和分销关系，单条确认。",
                "ops": [
                    {"api": "alibaba.product.follow.crossborder", "label": "关注商品", "brief": "把看中的商品加进关注，方便以后回看。", "cta": "确认关注"},
                    {"api": "alibaba.product.unfollow.crossborder", "label": "取消关注", "brief": "把已经关注的商品移出关注列表。", "cta": "确认取消关注"},
                    {"api": "alibaba.fenxiao.buyer.outproduct.relation.add", "label": "添加分销关系", "brief": "把商品加进你的分销商品里，后续下单或代发用。", "cta": "建立分销关系"},
                ],
            },
        ],
    },
    {
        "id": "orders",
        "name": "订单",
        "icon": "单",
        "intro": "查订单、预览下单、创建订单、拿付款链接、取消和确认收货。",
        "groups": [
            {
                "name": "先查订单",
                "desc": "订单和详情只是查看；先找到订单号，再办后面的事。",
                "ops": [
                    {"api": "alibaba.trade.getBuyerOrderList", "label": "订单列表", "brief": "看看最近买了什么；没有订单会直接显示没有。", "cta": "查看订单"},
                    {"api": "alibaba.trade.get.buyerView", "label": "订单详情", "brief": "按订单号看这笔订单的商品、金额和状态。", "cta": "查看详情"},
                    {"api": "alibaba.trade.receiveAddress.get", "label": "我的收货地址", "brief": "看看账号里保存的收货地址，下单前核对。", "cta": "查看地址"},
                    {"api": "alibaba.trade.payWay.query", "label": "可用的支付方式", "brief": "看这笔订单能用什么方式付款。", "cta": "查支付方式"},
                    {"api": "alibaba.trade.pay.protocolPay.isopen", "label": "免密支付是否开通", "brief": "看看账号有没有开通免密或代扣，避免付款时卡住。", "cta": "检查状态"},
                    {"api": "repurchase.contract.get", "label": "复购合约", "brief": "看看有没有复购合约，方便长期采购。", "cta": "查复购合约"},
                ],
            },
            {
                "name": "下单与付款",
                "desc": "先预览再创建；创建后只给付款入口，不自动打开、不自动付款。",
                "ops": [
                    {"api": "alibaba.createOrder.preview", "label": "下单前预览", "brief": "先检查库存、起批量、代销关系和优惠，没问题再下单。", "cta": "预览订单"},
                    {"api": "alibaba.trade.fastCreateOrder", "label": "快速创建订单", "brief": "填收货地址和商品数量，直接创建 1688 订单。", "cta": "创建订单"},
                    {"api": "alibaba.alipay.url.get", "label": "取订单支付链接", "brief": "按订单号拿付款链接；不会自动打开，也不会自动付。", "cta": "获取支付链接"},
                    {"api": "alibaba.trade.pay.protocolPay.preparePay", "label": "发起免密支付", "brief": "用免密或代扣付款；会真实扣款，提交前必须确认。", "cta": "确认发起支付"},
                ],
            },
            {
                "name": "订单变更",
                "desc": "取消、备忘、留言和确认收货都会改真实订单，提交前确认。",
                "ops": [
                    {"api": "alibaba.trade.cancel", "label": "取消订单", "brief": "取消指定订单；取消后不能恢复，提交前看清楚。", "cta": "确认取消订单"},
                    {"api": "alibaba.order.memoAdd", "label": "写订单备忘", "brief": "给订单加一条自己的备忘，方便后面跟进。", "cta": "保存备忘"},
                    {"api": "alibaba.trade.addFeedback", "label": "补充订单留言", "brief": "给订单补充一句话，供应商能看到。", "cta": "提交留言"},
                    {"api": "trade.receivegoods.confirm", "label": "确认收货", "brief": "确认已经收到货，订单会进入下一阶段。", "cta": "确认收货"},
                ],
            },
        ],
    },
    {
        "id": "logistics",
        "name": "物流",
        "icon": "运",
        "intro": "按订单号看发哪家物流、单号是多少、包裹走到哪了。",
        "groups": [
            {
                "name": "查物流",
                "desc": "先查订单物流，再按单号跟进；只是查看。",
                "ops": [
                    {"api": "alibaba.trade.getLogisticsInfos.buyerView", "label": "订单物流信息", "brief": "看这笔订单发哪家物流、单号是多少。", "cta": "查物流信息"},
                    {"api": "alibaba.trade.getLogisticsTraceInfo.buyerView", "label": "物流轨迹", "brief": "看包裹现在走到哪一步。", "cta": "查物流轨迹"},
                    {"api": "alibaba.logistics.OpQueryLogisticCompanyList.offline", "label": "可用物流公司", "brief": "查 1688 支持的物流公司，发货或退货填单号时用。", "cta": "查物流公司"},
                ],
            },
        ],
    },
    {
        "id": "after_sales",
        "name": "退款售后",
        "icon": "退",
        "intro": "查退款进度、算最多能退多少、创建退款和提交退货物流。",
        "groups": [
            {
                "name": "退款查询",
                "desc": "先看清楚退款原因、退款单和可退金额，再决定要不要发起。",
                "ops": [
                    {"api": "alibaba.trade.getRefundReasonList", "label": "退款原因选项", "brief": "看看这笔订单能选哪些退款或退货原因。", "cta": "查退款原因"},
                    {"api": "alibaba.trade.refund.buyer.queryOrderRefundList", "label": "退款单列表", "brief": "查所有退款单，先看进度。", "cta": "查看退款单"},
                    {"api": "alibaba.trade.refund.OpQueryBatchRefundByOrderIdAndStatus", "label": "按订单查退款", "brief": "按订单号和状态看退款单详情。", "cta": "查退款详情"},
                    {"api": "alibaba.trade.refund.OpQueryOrderRefund", "label": "按退款单号查详情", "brief": "按退款单号看这笔退款详情。", "cta": "查退款单"},
                    {"api": "alibaba.trade.refund.OpQueryOrderRefundOperationList", "label": "退款操作记录", "brief": "看退款处理到哪一步、卡在哪里。", "cta": "查操作记录"},
                    {"api": "alibaba.trade.getMaxRefundFee", "label": "最多能退多少", "brief": "先算这笔订单最多能退多少，避免填错金额。", "cta": "计算可退金额"},
                ],
            },
            {
                "name": "退款操作",
                "desc": "这些会动真实资金和售后状态；凭证上传暂时要去 1688 后台，其他操作逐笔确认。",
                "ops": [
                    {"api": "alibaba.trade.uploadRefundVoucher", "label": "上传退款凭证", "brief": "退款或退货要传凭证；当前页面还不能选文件，请到 1688 后台上传。", "cta": "查看上传说明"},
                    {"api": "alibaba.trade.createRefund", "label": "创建退款申请", "brief": "按订单发起退款或退货；提交前核对金额和原因。", "cta": "确认创建退款"},
                    {"api": "alibaba.trade.refund.returnGoods", "label": "提交退货物流", "brief": "填退货的物流公司和单号。", "cta": "确认提交退货"},
                ],
            },
        ],
    },
    {
        "id": "supply_change",
        "name": "换供应商",
        "icon": "换",
        "intro": "原供应商不合适时，把要换的商品放进跟踪，再发起换供、看进度、回填结果。",
        "groups": [
            {
                "name": "商品监控",
                "desc": "把要换供的商品加入跟踪，或看现在跟踪了哪些商品。",
                "ops": [
                    {"api": "fenxiao.supply.queryMonitorProductList", "label": "跟踪中的商品", "brief": "看现在有哪些商品在换供跟踪里。", "cta": "查看监控"},
                    {"api": "fenxiao.supply.addMonitorProduct", "label": "加入换供跟踪", "brief": "把商品加入跟踪，之后有变化能回看。", "cta": "确认加入"},
                    {"api": "fenxiao.supply.deleteMonitorProduct", "label": "移出换供跟踪", "brief": "不再跟踪这个商品。", "cta": "确认移出"},
                ],
            },
            {
                "name": "换供应商",
                "desc": "发起换供、回填结果；会改真实供应关系，提交前确认。",
                "ops": [
                    {"api": "open.agent.supplyChange", "label": "发起换供", "brief": "让 1688 帮你为指定商品找替代供应商。", "cta": "发起换供"},
                    {"api": "open.agent.supplyChangeDataFeedback", "label": "回填换供结果", "brief": "把换供结果交回 1688，方便后续跟进。", "cta": "提交结果"},
                ],
            },
        ],
    },
]

FIELDS = {
    "alibaba.search.relation.supply": [
        {"key": "keyword", "label": "关键词", "placeholder": "例如 收纳盒 / 折叠椅", "required": True},
        {"key": "pageNum", "label": "页码", "type": "number", "default": 1},
        {"key": "pageSize", "label": "每页条数", "type": "number", "default": 20},
    ],
    "alibaba.member.getRelationUserInfo": [
        {"key": "pageNum", "label": "页码", "type": "number", "default": 1},
        {"key": "pageSize", "label": "每页条数", "type": "number", "default": 20},
    ],
    "product.keywords.search": [
        {"key": "keywords", "label": "关键词", "placeholder": "例如 收纳盒", "required": True},
        {"key": "pageNum", "label": "页码", "type": "number", "default": 1},
        {"key": "pageSize", "label": "每页条数", "type": "number", "default": 20},
    ],
    "open.agent.deepSearch": [
        {"key": "keyword", "label": "找货关键词", "placeholder": "例如 厨房置物架", "required": True},
    ],
    "alibaba.product.simple.get": [
        {"key": "productIds", "label": "商品编号", "placeholder": "多个用英文逗号分隔", "required": True, "list_split": ","},
    ],
    "alibaba.product.follow.crossborder": [
        {"key": "productId", "label": "商品编号", "placeholder": "1688 商品编号", "required": True},
    ],
    "alibaba.product.unfollow.crossborder": [
        {"key": "productId", "label": "商品编号", "placeholder": "1688 商品编号", "required": True},
    ],
    "alibaba.fenxiao.buyer.outproduct.relation.add": [
        {"key": "productId", "label": "商品编号", "placeholder": "1688 商品编号", "required": True},
    ],
    "alibaba.trade.getBuyerOrderList": [
        {"key": "page", "label": "页码", "type": "number", "default": 1},
        {"key": "pageSize", "label": "每页条数", "type": "number", "default": 20},
    ],
    "alibaba.trade.get.buyerView": [
        {"key": "orderId", "label": "订单号", "placeholder": "从订单列表复制", "required": True},
    ],
    "alibaba.trade.payWay.query": [
        {"key": "orderId", "label": "订单号", "placeholder": "要查支付方式的订单", "required": True},
    ],
    "alibaba.trade.pay.protocolPay.preparePay": [
        {"key": "orderId", "label": "订单号", "placeholder": "要发起代扣的订单", "required": True},
    ],
    "alibaba.trade.cancel": [
        {"key": "orderId", "label": "订单号", "placeholder": "要取消的订单", "required": True},
        {"key": "reason", "label": "取消原因", "type": "textarea", "placeholder": "填写取消原因"},
    ],
    "alibaba.order.memoAdd": [
        {"key": "orderId", "label": "订单号", "placeholder": "要加备忘的订单", "required": True},
        {"key": "memo", "label": "备忘内容", "type": "textarea", "placeholder": "500 字以内", "required": True},
    ],
    "alibaba.trade.addFeedback": [
        {"key": "orderId", "label": "订单号", "placeholder": "要留言的订单", "required": True},
        {"key": "message", "label": "留言内容", "type": "textarea", "placeholder": "给供应商的留言", "required": True},
    ],
    "trade.receivegoods.confirm": [
        {"key": "orderId", "label": "订单号", "placeholder": "确认收货的订单", "required": True},
    ],
    "alibaba.alipay.url.get": [
        {"key": "orderIds", "label": "订单号", "placeholder": "多个用英文逗号分隔", "required": True, "list_split": ","},
    ],
    "alibaba.trade.getLogisticsInfos.buyerView": [
        {"key": "orderId", "label": "订单号", "placeholder": "查物流的订单", "required": True},
    ],
    "alibaba.trade.getLogisticsTraceInfo.buyerView": [
        {"key": "orderId", "label": "订单号", "placeholder": "查轨迹的订单", "required": True},
    ],
    "alibaba.trade.getRefundReasonList": [
        {"key": "orderId", "label": "订单号", "placeholder": "要退款/退货的订单", "required": True},
    ],
    "alibaba.trade.refund.OpQueryBatchRefundByOrderIdAndStatus": [
        {"key": "orderId", "label": "订单号", "placeholder": "查退款单的订单", "required": True},
    ],
    "alibaba.trade.refund.OpQueryOrderRefund": [
        {"key": "refundId", "label": "退款单号", "placeholder": "从退款列表复制", "required": True},
    ],
    "alibaba.trade.refund.OpQueryOrderRefundOperationList": [
        {"key": "refundId", "label": "退款单号", "placeholder": "查操作记录的退款单", "required": True},
    ],
    "alibaba.trade.getMaxRefundFee": [
        {"key": "orderId", "label": "订单号", "placeholder": "计算可退金额的订单", "required": True},
    ],
    "alibaba.trade.uploadRefundVoucher": [
        {"key": "refundId", "label": "退款单号", "placeholder": "要上传凭证的退款单", "required": True},
    ],
    "alibaba.trade.createRefund": [
        {"key": "orderId", "label": "订单号", "placeholder": "要发起退款的订单", "required": True},
        {"key": "reason", "label": "退款原因", "placeholder": "从退款原因里选一个", "required": True},
        {"key": "amount", "label": "退款金额", "type": "number", "placeholder": "先算最多能退多少"},
        {"key": "description", "label": "退款说明", "type": "textarea", "placeholder": "补充说明"},
    ],
    "alibaba.trade.refund.returnGoods": [
        {"key": "refundId", "label": "退款单号", "placeholder": "要提交退货的退款单", "required": True},
        {"key": "logisticsCompany", "label": "物流公司", "placeholder": "物流公司名称", "required": True},
        {"key": "logisticsNo", "label": "物流单号", "placeholder": "退货物流单号", "required": True},
    ],
    "fenxiao.supply.addMonitorProduct": [
        {"key": "productId", "label": "商品编号", "placeholder": "要监控的商品", "required": True},
    ],
    "fenxiao.supply.deleteMonitorProduct": [
        {"key": "productId", "label": "商品编号", "placeholder": "要删除监控的商品", "required": True},
    ],
    "repurchase.contract.get": [
        {"key": "page", "label": "页码", "type": "number", "default": 1},
        {"key": "pageSize", "label": "每页条数", "type": "number", "default": 20},
    ],
}

# 下单类表单需要组装成官方要求的 addressParam / cargoParamList 结构。
ORDER_FIELDS = [
    {"key": "flow", "label": "下单场景", "type": "select", "default": "general", "group": "下单设置",
     "options": [
         {"value": "general", "label": "普通采购"},
         {"value": "saleproxy", "label": "代销下单"},
         {"value": "fenxiao", "label": "分销订单"},
     ]},
    {"key": "message", "label": "买家留言", "type": "textarea", "group": "下单设置", "placeholder": "500 字以内，可留空"},
    {"key": "address.fullName", "label": "收货人", "required": True, "group": "收货地址", "placeholder": "真实姓名"},
    {"key": "address.mobile", "label": "手机号", "required": True, "group": "收货地址", "placeholder": "11 位手机号"},
    {"key": "address.phone", "label": "固定电话", "group": "收货地址", "placeholder": "座机号，选填"},
    {"key": "address.provinceText", "label": "省", "required": True, "group": "收货地址", "placeholder": "如：浙江省"},
    {"key": "address.cityText", "label": "市", "required": True, "group": "收货地址", "placeholder": "如：杭州市"},
    {"key": "address.areaText", "label": "区/县", "required": True, "group": "收货地址", "placeholder": "如：滨江区"},
    {"key": "address.townText", "label": "街道/镇", "group": "收货地址", "placeholder": "如：西兴街道"},
    {"key": "address.address", "label": "详细地址", "type": "textarea", "required": True, "group": "收货地址", "placeholder": "街道门牌，最多 200 字"},
    {"key": "address.postCode", "label": "邮编", "group": "收货地址", "placeholder": "如：310000"},
    {"key": "cargo.offerId", "label": "商品编号", "required": True, "group": "商品明细", "placeholder": "1688 商品编号"},
    {"key": "cargo.specId", "label": "规格编号", "group": "商品明细", "placeholder": "有规格才填"},
    {"key": "cargo.quantity", "label": "采购数量", "type": "number", "required": True, "group": "商品明细", "placeholder": "必须达到起批量"},
]

OP_META = {
    "product.keywords.search": {"param_root": "param"},
    "alibaba.createOrder.preview": {"builder": "order", "cta": "预览订单"},
    "alibaba.trade.fastCreateOrder": {"builder": "order", "cta": "创建订单"},
    "alibaba.trade.uploadRefundVoucher": {"requires_file": True},
    "alibaba.alipay.url.get": {"list_split": True},
}


def fields_for(api_name: str) -> list[dict]:
    if api_name in {"alibaba.createOrder.preview", "alibaba.trade.fastCreateOrder"}:
        return ORDER_FIELDS
    return FIELDS.get(api_name, [])


def meta_for(api_name: str) -> dict:
    return OP_META.get(api_name, {})
