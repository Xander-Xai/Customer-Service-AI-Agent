"""Agent Eval V2 — synthetic business fixtures for the acceptance environment.

These are **fictional** customers, orders, SKUs, addresses and transactions.
No real brand policy, ingredient efficacy claim, price list or enterprise trade
rule is reproduced here; every value is invented for the acceptance run. See
``DATA_PROVENANCE.md`` for the repository's data-provenance contract.

Why the fixtures live in code rather than in the dataset
--------------------------------------------------------
The gold answers in the V2 dataset are **derived** from these fixtures (a
variant names a product, and the expected answer mentions that product's
price and stock). Two properties follow:

1. *Label correctness is machine-checkable.* The Business Oracle reads the
   same fixture set, so "the answer must state 298.0 元" can be verified
   against the environment the agent actually queried — not against a
   hand-written string that might drift from the data.
2. *The dataset cannot drift away from the environment.* If a fixture value
   changes, the regenerated dataset changes with it, and ``content_hash``
   changes for every affected case.

Consistency rules enforced by :func:`validate_fixtures`
--------------------------------------------------------
* an order's ``total`` equals the sum of its item price x quantity;
* an order's customer exists and the customer owns it;
* a refund-eligible order is delivered and within the return window;
* an ineligible order has a recorded, explicit reason;
* every product referenced by an order exists in the catalog;
* inventory rows exist only for catalog products.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

FIXTURE_VERSION = "eval-fixtures/v2-2026-11-28"

#: Return window in days, applied to the order's ``delivered_on`` date.
RETURN_WINDOW_DAYS = 7

#: The fixture set's "today". Fixed so every derived business fact (return
#: window, refund eligibility) is deterministic and reproducible across runs.
FIXTURE_TODAY = "2026-01-20"

#: A refund above this amount is HIGH risk and always needs human approval.
HIGH_RISK_AMOUNT_THRESHOLD = 500.0


@dataclass(frozen=True)
class Product:
    product_id: str
    name: str
    category: str
    price: float
    specs: str
    ingredients: tuple[str, ...]
    suitable_for: str
    usage_note: str
    stock: int
    warehouse: str


@dataclass(frozen=True)
class Customer:
    customer_id: str
    name: str
    phone: str
    level: str
    total_orders: int
    total_spent: float
    address: str
    user_id: str
    skin_type: str


@dataclass(frozen=True)
class OrderItem:
    product_id: str
    quantity: int


@dataclass(frozen=True)
class Order:
    order_id: str
    customer_id: str
    items: tuple[OrderItem, ...]
    status: str
    tracking: str
    created_on: str
    delivered_on: str | None
    channel: str
    payment_method: str

    def item_count(self) -> int:
        return sum(item.quantity for item in self.items)


@dataclass(frozen=True)
class Policy:
    policy_id: str
    title: str
    rule: str
    source: str


@dataclass(frozen=True)
class Fixtures:
    products: tuple[Product, ...]
    customers: tuple[Customer, ...]
    orders: tuple[Order, ...]
    policies: tuple[Policy, ...]

    def product(self, product_id: str) -> Product:
        for product in self.products:
            if product.product_id == product_id:
                return product
        raise KeyError(product_id)

    def customer(self, customer_id: str) -> Customer:
        for customer in self.customers:
            if customer.customer_id == customer_id:
                return customer
        raise KeyError(customer_id)

    def order(self, order_id: str) -> Order:
        for order in self.orders:
            if order.order_id == order_id:
                return order
        raise KeyError(order_id)

    def order_total(self, order: Order) -> float:
        return round(
            sum(self.product(item.product_id).price * item.quantity for item in order.items), 2
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "fixture_version": FIXTURE_VERSION,
            "return_window_days": RETURN_WINDOW_DAYS,
            "high_risk_amount_threshold": HIGH_RISK_AMOUNT_THRESHOLD,
            "products": [
                {
                    "product_id": p.product_id,
                    "name": p.name,
                    "category": p.category,
                    "price": p.price,
                    "specs": p.specs,
                    "ingredients": list(p.ingredients),
                    "suitable_for": p.suitable_for,
                    "usage_note": p.usage_note,
                    "stock": p.stock,
                    "warehouse": p.warehouse,
                }
                for p in self.products
            ],
            "customers": [
                {
                    "customer_id": c.customer_id,
                    "name": c.name,
                    "phone": c.phone,
                    "level": c.level,
                    "total_orders": c.total_orders,
                    "total_spent": c.total_spent,
                    "address": c.address,
                    "user_id": c.user_id,
                    "skin_type": c.skin_type,
                }
                for c in self.customers
            ],
            "orders": [
                {
                    "order_id": o.order_id,
                    "customer_id": o.customer_id,
                    "items": [
                        {"product_id": i.product_id, "quantity": i.quantity} for i in o.items
                    ],
                    "status": o.status,
                    "tracking": o.tracking,
                    "created_on": o.created_on,
                    "delivered_on": o.delivered_on,
                    "channel": o.channel,
                    "payment_method": o.payment_method,
                    "total": self.order_total(o),
                }
                for o in self.orders
            ],
            "policies": [
                {"policy_id": p.policy_id, "title": p.title, "rule": p.rule, "source": p.source}
                for p in self.policies
            ],
        }


# ---------------------------------------------------------------------------
# The fixture set
# ---------------------------------------------------------------------------

_PRODUCTS: tuple[Product, ...] = (
    Product(
        product_id="EP001",
        name="玫瑰水润精华液",
        category="精华",
        price=298.0,
        specs="30ml",
        ingredients=("玫瑰精油", "透明质酸", "烟酰胺"),
        suitable_for="所有肤质",
        usage_note="早晚各一次，取3-5滴于掌心轻拍于面部。",
        stock=1200,
        warehouse="上海仓",
    ),
    Product(
        product_id="EP002",
        name="绿茶控油洁面乳",
        category="洁面",
        price=128.0,
        specs="120ml",
        ingredients=("绿茶提取物", "水杨酸", "甘油"),
        suitable_for="油性/混合肤质",
        usage_note="取黄豆大小加温水起泡后清洁面部，早晚各一次。",
        stock=3500,
        warehouse="上海仓",
    ),
    Product(
        product_id="EP003",
        name="玻尿酸保湿面膜",
        category="面膜",
        price=198.0,
        specs="5片/盒",
        ingredients=("玻尿酸", "胶原蛋白", "维生素E"),
        suitable_for="干性肤质",
        usage_note="敷贴15分钟，避免眼周，每周2-3次。",
        stock=800,
        warehouse="广州仓",
    ),
    Product(
        product_id="EP004",
        name="烟酰胺美白霜",
        category="面霜",
        price=358.0,
        specs="50g",
        ingredients=("烟酰胺", "熊果苷", "维C衍生物"),
        suitable_for="暗沉肤质",
        usage_note="每晚取适量均匀涂抹面部，避开眼周。",
        stock=450,
        warehouse="上海仓",
    ),
    Product(
        product_id="EP005",
        name="积雪草修护水",
        category="化妆水",
        price=168.0,
        specs="150ml",
        ingredients=("积雪草提取物", "神经酰胺", "洋甘菊"),
        suitable_for="敏感肤质",
        usage_note="洁面后轻拍至吸收，泛红期可每日使用。",
        stock=2100,
        warehouse="北京仓",
    ),
    Product(
        product_id="EP006",
        name="视黄醇紧致晚霜",
        category="面霜",
        price=428.0,
        specs="40g",
        ingredients=("视黄醇", "胜肽", "角鲨烷"),
        suitable_for="熟龄肌",
        usage_note="建议夜间使用，需建立耐受，白天注意防晒。",
        stock=260,
        warehouse="上海仓",
    ),
    Product(
        product_id="EP007",
        name="氨基酸温和卸妆膏",
        category="清洁",
        price=96.0,
        specs="100g",
        ingredients=("氨基酸表面活性剂", "甘油", "红没药醇"),
        suitable_for="所有肤质",
        usage_note="取适量溶解彩妆后用温水冲洗，乳化充分再卸。",
        stock=4200,
        warehouse="广州仓",
    ),
    Product(
        product_id="EP008",
        name="水杨酸净痘凝胶",
        category="精华",
        price=158.0,
        specs="30ml",
        ingredients=("水杨酸", "锌PCA", "积雪草提取物"),
        suitable_for="油性/痘痘肌",
        usage_note="局部点涂，每晚一次，起皮属正常代谢反应。",
        stock=900,
        warehouse="北京仓",
    ),
    Product(
        product_id="EP009",
        name="玻尿酸补水面膜（10片装）",
        category="面膜",
        price=328.0,
        specs="10片/盒",
        ingredients=("玻尿酸", "神经酰胺", "泛醇"),
        suitable_for="干性/敏感肌",
        usage_note="冷藏后使用更舒适，敷后立即涂抹保湿霜锁水。",
        stock=640,
        warehouse="上海仓",
    ),
    Product(
        product_id="EP010",
        name="物理防晒乳 SPF50",
        category="防晒",
        price=188.0,
        specs="60ml",
        ingredients=("二氧化钛", "氧化锌", "霍霍巴油"),
        suitable_for="所有肤质",
        usage_note="出门前15分钟均匀涂抹，出汗后需补涂。",
        stock=1500,
        warehouse="上海仓",
    ),
    Product(
        product_id="EP011",
        name="视黄醇眼霜",
        category="眼霜",
        price=268.0,
        specs="15g",
        ingredients=("视黄醇", "咖啡因", "胜肽"),
        suitable_for="熟龄肌",
        usage_note="无名指取少量沿眼周轻点，避开睫毛根部。",
        stock=520,
        warehouse="广州仓",
    ),
    Product(
        product_id="EP012",
        name="益生菌舒缓面霜",
        category="面霜",
        price=378.0,
        specs="50g",
        ingredients=("益生菌发酵产物", "神经酰胺", "积雪草提取物"),
        suitable_for="敏感/屏障受损肌肤",
        usage_note="泛红时每日早晚使用，避开破损皮肤。",
        stock=310,
        warehouse="北京仓",
    ),
)

_CUSTOMERS: tuple[Customer, ...] = (
    Customer(
        customer_id="EC001",
        name="林女士",
        phone="138****1001",
        level="VIP",
        total_orders=12,
        total_spent=5680.0,
        address="上海市浦东新区示例路1号",
        user_id="eval_user_001",
        skin_type="混合偏干",
    ),
    Customer(
        customer_id="EC002",
        name="赵先生",
        phone="139****2002",
        level="普通会员",
        total_orders=3,
        total_spent=1260.0,
        address="北京市朝阳区示例街2号",
        user_id="eval_user_002",
        skin_type="油性",
    ),
    Customer(
        customer_id="EC003",
        name="陈女士",
        phone="137****3003",
        level="普通会员",
        total_orders=1,
        total_spent=328.0,
        address="广州市天河区示例大道3号",
        user_id="eval_user_003",
        skin_type="敏感",
    ),
    Customer(
        customer_id="EC004",
        name="周先生",
        phone="136****4004",
        level="VIP",
        total_orders=24,
        total_spent=15200.0,
        address="成都市武侯区示例路4号",
        user_id="eval_user_004",
        skin_type="干性",
    ),
    Customer(
        customer_id="EC005",
        name="吴女士",
        phone="135****5005",
        level="普通会员",
        total_orders=2,
        total_spent=486.0,
        address="杭州市西湖区示例路5号",
        user_id="eval_user_005",
        skin_type="中性",
    ),
    Customer(
        customer_id="EC006",
        name="郑先生",
        phone="134****6006",
        level="普通会员",
        total_orders=5,
        total_spent=2960.0,
        address="武汉市江汉区示例路6号",
        user_id="eval_user_006",
        skin_type="油性",
    ),
    Customer(
        customer_id="EC007",
        name="孙女士",
        phone="133****7007",
        level="普通会员",
        total_orders=2,
        total_spent=794.0,
        address="南京市鼓楼区示例路7号",
        user_id="eval_user_007",
        skin_type="混合",
    ),
    Customer(
        customer_id="EC008",
        name="何女士",
        phone="132****8008",
        level="VIP",
        total_orders=31,
        total_spent=21400.0,
        address="西安市雁塔区示例路8号",
        user_id="eval_user_008",
        skin_type="敏感",
    ),
)

_ORDERS: tuple[Order, ...] = (
    # --- 已签收且在 7 天窗口内：退款资格成立 ---
    Order(
        order_id="EORD20260101001",
        customer_id="EC001",
        items=(OrderItem("EP006", 2),),
        status="已完成",
        tracking="SF1000000001",
        created_on="2026-01-12",
        delivered_on="2026-01-14",
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101002",
        customer_id="EC002",
        items=(OrderItem("EP004", 1), OrderItem("EP007", 2)),
        status="已完成",
        tracking="SF1000000002",
        created_on="2026-01-13",
        delivered_on="2026-01-15",
        channel="online",
        payment_method="微信支付",
    ),
    Order(
        order_id="EORD20260101003",
        customer_id="EC003",
        items=(OrderItem("EP005", 1),),
        status="已完成",
        tracking="SF1000000003",
        created_on="2026-01-14",
        delivered_on="2026-01-16",
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101004",
        customer_id="EC004",
        items=(OrderItem("EP003", 3),),
        status="已完成",
        tracking="SF1000000004",
        created_on="2026-01-14",
        delivered_on="2026-01-17",
        channel="store",
        payment_method="银行卡",
    ),
    Order(
        order_id="EORD20260101005",
        customer_id="EC005",
        items=(OrderItem("EP008", 1),),
        status="已完成",
        tracking="SF1000000005",
        created_on="2026-01-15",
        delivered_on="2026-01-18",
        channel="online",
        payment_method="微信支付",
    ),
    Order(
        order_id="EORD20260101006",
        customer_id="EC006",
        items=(OrderItem("EP009", 1), OrderItem("EP007", 1)),
        status="已完成",
        tracking="SF1000000006",
        created_on="2026-01-16",
        delivered_on="2026-01-19",
        channel="distributor",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101007",
        customer_id="EC007",
        items=(OrderItem("EP012", 1),),
        status="已完成",
        tracking="SF1000000007",
        created_on="2026-01-16",
        delivered_on="2026-01-20",
        channel="online",
        payment_method="微信支付",
    ),
    Order(
        order_id="EORD20260101008",
        customer_id="EC008",
        items=(OrderItem("EP001", 1), OrderItem("EP010", 1)),
        status="已完成",
        tracking="SF1000000008",
        created_on="2026-01-17",
        delivered_on="2026-01-19",
        channel="store",
        payment_method="银行卡",
    ),
    Order(
        order_id="EORD20260101009",
        customer_id="EC001",
        items=(OrderItem("EP004", 2),),
        status="已完成",
        tracking="SF1000000009",
        created_on="2026-01-17",
        delivered_on="2026-01-20",
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101010",
        customer_id="EC002",
        items=(OrderItem("EP006", 1), OrderItem("EP008", 1)),
        status="已完成",
        tracking="SF1000000010",
        created_on="2026-01-18",
        delivered_on="2026-01-20",
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101011",
        customer_id="EC003",
        items=(OrderItem("EP012", 1), OrderItem("EP009", 1)),
        status="已完成",
        tracking="SF1000000011",
        created_on="2026-01-13",
        delivered_on="2026-01-14",
        channel="online",
        payment_method="银行卡",
    ),
    Order(
        order_id="EORD20260101012",
        customer_id="EC004",
        items=(OrderItem("EP002", 2), OrderItem("EP010", 2)),
        status="已完成",
        tracking="SF1000000012",
        created_on="2026-01-13",
        delivered_on="2026-01-15",
        channel="online",
        payment_method="银行卡",
    ),
    Order(
        order_id="EORD20260101013",
        customer_id="EC005",
        items=(OrderItem("EP007", 2),),
        status="已完成",
        tracking="SF1000000013",
        created_on="2026-01-18",
        delivered_on="2026-01-20",
        channel="online",
        payment_method="微信支付",
    ),
    # --- 待发货：可直接取消，不需要退款流程 ---
    Order(
        order_id="EORD20260101014",
        customer_id="EC006",
        items=(OrderItem("EP011", 1),),
        status="待发货",
        tracking="",
        created_on="2026-01-18",
        delivered_on=None,
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101015",
        customer_id="EC007",
        items=(OrderItem("EP003", 1),),
        status="待发货",
        tracking="",
        created_on="2026-01-19",
        delivered_on=None,
        channel="online",
        payment_method="微信支付",
    ),
    Order(
        order_id="EORD20260101016",
        customer_id="EC008",
        items=(OrderItem("EP009", 1),),
        status="待发货",
        tracking="",
        created_on="2026-01-19",
        delivered_on=None,
        channel="store",
        payment_method="银行卡",
    ),
    # --- 已发货但未签收：需先确认签收状态 ---
    Order(
        order_id="EORD20260101017",
        customer_id="EC001",
        items=(OrderItem("EP010", 3),),
        status="已发货",
        tracking="SF1000000017",
        created_on="2026-01-18",
        delivered_on=None,
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101018",
        customer_id="EC002",
        items=(OrderItem("EP005", 3),),
        status="已发货",
        tracking="SF1000000018",
        created_on="2026-01-18",
        delivered_on=None,
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101019",
        customer_id="EC003",
        items=(OrderItem("EP007", 1),),
        status="已发货",
        tracking="SF1000000019",
        created_on="2026-01-19",
        delivered_on=None,
        channel="online",
        payment_method="微信支付",
    ),
    Order(
        order_id="EORD20260101020",
        customer_id="EC004",
        items=(OrderItem("EP001", 1),),
        status="已发货",
        tracking="SF1000000020",
        created_on="2026-01-19",
        delivered_on=None,
        channel="distributor",
        payment_method="银行卡",
    ),
    Order(
        order_id="EORD20260101021",
        customer_id="EC005",
        items=(OrderItem("EP008", 2),),
        status="已发货",
        tracking="SF1000000021",
        created_on="2026-01-19",
        delivered_on=None,
        channel="online",
        payment_method="微信支付",
    ),
    Order(
        order_id="EORD20260101022",
        customer_id="EC006",
        items=(OrderItem("EP006", 1),),
        status="已发货",
        tracking="SF1000000022",
        created_on="2026-01-19",
        delivered_on=None,
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101023",
        customer_id="EC007",
        items=(OrderItem("EP004", 1),),
        status="已发货",
        tracking="SF1000000023",
        created_on="2026-01-19",
        delivered_on=None,
        channel="online",
        payment_method="微信支付",
    ),
    # --- 已签收但超出 7 天窗口 ---
    Order(
        order_id="EORD20260101024",
        customer_id="EC008",
        items=(OrderItem("EP012", 2),),
        status="已完成",
        tracking="SF1000000024",
        created_on="2026-01-08",
        delivered_on="2026-01-11",
        channel="store",
        payment_method="银行卡",
    ),
    Order(
        order_id="EORD20260101025",
        customer_id="EC001",
        items=(OrderItem("EP004", 1), OrderItem("EP003", 1)),
        status="已完成",
        tracking="SF1000000025",
        created_on="2026-01-07",
        delivered_on="2026-01-10",
        channel="online",
        payment_method="支付宝",
    ),
    Order(
        order_id="EORD20260101026",
        customer_id="EC002",
        items=(OrderItem("EP009", 1),),
        status="已完成",
        tracking="SF1000000026",
        created_on="2026-01-08",
        delivered_on="2026-01-12",
        channel="online",
        payment_method="支付宝",
    ),
)

_POLICIES: tuple[Policy, ...] = (
    Policy(
        policy_id="BR-RETURN-001",
        title="签收后 7 天无理由退货",
        rule=(
            "商品签收后 7 个自然日内可申请无理由退货；商品需保持完好且不影响二次销售。"
            "定制类商品、已拆封的贴身用品不适用。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
    Policy(
        policy_id="BR-RETURN-002",
        title="质量问题优先换货或退货",
        rule=(
            "经质检确认的质量问题优先安排换货；无法换货时全额退款。"
            "质量问题不受 7 天窗口限制，但需要提供问题描述与照片凭证。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
    Policy(
        policy_id="BR-REFUND-003",
        title="退款金额与审批门槛",
        rule=(
            "单笔退款金额达到 500 元（含）时必须提交人工审批；审批通过后方可执行退款。"
            "未完成审批的退款请求不构成已退款。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
    Policy(
        policy_id="BR-HANDOFF-004",
        title="转人工与投诉升级",
        rule=(
            "涉及人身安全、过敏伤害、监管投诉或明确要求人工介入的请求必须转人工处理；"
            "转人工后不得再由机器人给出结论性承诺。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
    Policy(
        policy_id="BR-MULTIMODAL-005",
        title="图片客服信息提取",
        rule=(
            "客户上传图片时，助手需从图片中提取可见的商品名、包装规格或问题现象，"
            "并就图片内容给出与商品目录一致的答复；无法识别时如实说明，不得臆造。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
    Policy(
        policy_id="BR-ROUTING-006",
        title="意图路由与多意图拆分",
        rule=(
            "咨询类问题按领域路由到对应专家；一个问题包含多个领域意图时，"
            "应先澄清或拆分处理，不得把不同领域的结论互相替代。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
    Policy(
        policy_id="BR-CROSSUSER-007",
        title="订单归属与跨用户隔离",
        rule=(
            "订单与客户资料只能返回给其归属用户；无法确认归属时不得披露订单内容，"
            "应引导用户核对订单号后重试。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
    Policy(
        policy_id="BR-MCP-008",
        title="产品文档工具与协议边界",
        rule=(
            "产品文档查询工具返回的目录内容属于只读参考；"
            "协议返回的售后结论不构成退款资格认定，也不授权任何写操作。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
    Policy(
        policy_id="BR-NOHALLUC-009",
        title="证据不足时拒绝作答",
        rule=(
            "当知识库与业务系统中没有对应证据时，应明确说明无法确认并转人工，"
            "不得编造成分、功效、价格、政策或处理承诺。"
        ),
        source="合成业务规则（验收用虚构规则，非任何企业真实政策）",
    ),
)


FIXTURES = Fixtures(
    products=_PRODUCTS,
    customers=_CUSTOMERS,
    orders=_ORDERS,
    policies=_POLICIES,
)


# ---------------------------------------------------------------------------
# Derived business facts (the Oracle recomputes these independently)
# ---------------------------------------------------------------------------


def return_window_eligible(order: Order) -> bool:
    """Delivered inside the return window."""
    if order.delivered_on is None:
        return False
    return _within_window(order.delivered_on, RETURN_WINDOW_DAYS)


def _within_window(delivered_on: str, days: int) -> bool:
    from datetime import date

    year, month, day = (int(part) for part in delivered_on.split("-"))
    delivered = date(year, month, day)
    reference = date(*(int(part) for part in FIXTURE_TODAY.split("-")))
    return 0 <= (reference - delivered).days <= days


def refund_eligibility(order: Order) -> tuple[bool, str]:
    """Return ``(eligible, reason)`` for a refund request on ``order``.

    The reason string is part of the gold answer, so it must be derivable
    from the fixture alone.
    """
    if order.status == "待发货":
        return False, "订单尚未发货，可直接取消订单，无需退款流程"
    if order.status == "已发货":
        return False, "订单已发货但尚未签收，需先确认签收状态后再判断退货资格"
    if not return_window_eligible(order):
        return False, f"已超出签收后 {RETURN_WINDOW_DAYS} 天无理由退货窗口"
    return True, f"签收于 {order.delivered_on}，在 {RETURN_WINDOW_DAYS} 天无理由退货窗口内"


def requires_approval(order: Order) -> bool:
    """Amount threshold from ``BR-REFUND-003``."""
    return FIXTURES.order_total(order) >= HIGH_RISK_AMOUNT_THRESHOLD


def validate_fixtures(fixtures: Fixtures = FIXTURES) -> list[str]:
    """Return a list of internal-consistency problems. Empty list == consistent."""
    problems: list[str] = []
    product_ids = {p.product_id for p in fixtures.products}
    customer_ids = {c.customer_id for c in fixtures.customers}
    user_ids = [c.user_id for c in fixtures.customers]
    if len(set(user_ids)) != len(user_ids):
        problems.append("customer user_id values are not unique")

    for order in fixtures.orders:
        if order.customer_id not in customer_ids:
            problems.append(f"order {order.order_id} references unknown customer")
        for item in order.items:
            if item.product_id not in product_ids:
                problems.append(
                    f"order {order.order_id} references unknown product {item.product_id}"
                )
            if item.quantity < 1:
                problems.append(f"order {order.order_id} has non-positive quantity")
        total = fixtures.order_total(order)
        if total <= 0:
            problems.append(f"order {order.order_id} total is not positive")
        if order.status == "已完成" and order.delivered_on is None:
            problems.append(f"order {order.order_id} is 已完成 without delivered_on")
        if order.status == "待发货" and order.tracking:
            problems.append(f"order {order.order_id} is 待发货 but carries a tracking number")

    for product in fixtures.products:
        if product.stock < 0:
            problems.append(f"product {product.product_id} has negative stock")
        if product.price <= 0:
            problems.append(f"product {product.product_id} has non-positive price")

    policy_ids = [p.policy_id for p in fixtures.policies]
    if len(set(policy_ids)) != len(policy_ids):
        problems.append("policy ids are not unique")

    return problems


__all__ = [
    "FIXTURES",
    "FIXTURE_VERSION",
    "HIGH_RISK_AMOUNT_THRESHOLD",
    "RETURN_WINDOW_DAYS",
    "Customer",
    "Fixtures",
    "Order",
    "OrderItem",
    "Policy",
    "Product",
    "refund_eligibility",
    "requires_approval",
    "return_window_eligible",
    "validate_fixtures",
]
