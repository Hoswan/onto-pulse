"""OMS Domain ORM Models and Status Enums."""

from enum import IntEnum


class OrderStatus(IntEnum):
    """Canonical fulfillment status enforced in OMS backend."""

    PENDING = 0  # 待履约
    IN_TRANSIT = 1  # 履约中
    DELIVERED = 2  # 已签收
    ARCHIVED = 3  # 历史归档（注意：与PRD中“已结算”表述存在歧义，待协同确认）


class OrderModel(Base):  # noqa: F821
    __tablename__ = "t_ord_main"

    id: int
    customer_id: int
    total_amount_cents: int
    is_deleted: int


class FulfillmentModel(Base):  # noqa: F821
    __tablename__ = "t_ord_sub"

    id: int
    parent_order_id: int
    warehouse_id: int
    tracking_no: str
    status: int


class SettlementService:
    """Generates merchant settlement batches per fulfillment sub-order."""

    def create_settlement_batch(self, sub_orders: list[FulfillmentModel]) -> int:
        eligible = [s for s in sub_orders if s.status == OrderStatus.DELIVERED]
        return len(eligible)
