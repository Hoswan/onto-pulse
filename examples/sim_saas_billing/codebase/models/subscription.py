"""Simulated SaaS Billing ORM models, status enums, and business services."""

from enum import Enum


class SubscriptionStatus(str, Enum):
    """Canonical subscription lifecycle statuses in backend code.

    Note: deliberately missing FROZEN_LEGAL (exists in production DB) to trigger
    cross-source conflict detection during ontology mining.
    """

    ACTIVE = "ACTIVE"
    PAST_DUE = "PAST_DUE"
    TRIAL = "TRIAL"
    CHURNED = "CHURNED"


class EnterpriseAccount:
    """ORM model mapped to t_ent_account."""

    __tablename__ = "t_ent_account"

    id: int
    account_code: str
    company_name: str
    tier: str
    owner_email: str
    is_deleted: int


class SubscriptionContract:
    """ORM model mapped to t_sub_contract."""

    __tablename__ = "t_sub_contract"

    id: int
    account_id: int
    plan_code: str
    mrr_cents: int
    status: SubscriptionStatus
    is_deleted: int


class BillingService:
    """Core billing domain logic."""

    def get_recognized_mrr_statuses(self) -> list[str]:
        # Code counts both ACTIVE and PAST_DUE as active MRR (differs from PRD!)
        return [SubscriptionStatus.ACTIVE.value, SubscriptionStatus.PAST_DUE.value]

    def can_auto_renew(self, status: str) -> bool:
        return status == SubscriptionStatus.ACTIVE.value
