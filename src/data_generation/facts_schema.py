"""
facts_schema.py

Data model for the synthetic policy corpus.

Two levels are kept deliberately separate:
  - PolicyDocument: document-level identity (which policy, which version,
    when it is valid, what it supersedes).
  - FactRecord: individual fact-level content belonging to a document
    (one row per stated fact, e.g. "overdraft_fee_cap = 35.00").

This file belongs to the generation step only. The runtime ingestion
pipeline does not import this module or read its output directly. It
independently re-extracts facts from the rendered documents at ingestion
time. This keeps the ground-truth generation data separate from anything
the retrieval/generation system actually queries at runtime.
"""

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Optional


class Category(str, Enum):
    CREDIT_CARDS = "credit_cards"
    PERSONAL_LOANS = "personal_loans"
    OVERDRAFTS = "overdrafts"
    SAVINGS_ACCOUNTS = "savings_accounts"
    CURRENT_ACCOUNTS = "current_accounts"
    PAYMENT_DISPUTES = "payment_disputes"
    CHARGEBACKS = "chargebacks"
    FRAUD_REPORTING = "fraud_reporting"
    COMPLAINTS = "complaints"
    VULNERABLE_CUSTOMER_SUPPORT = "vulnerable_customer_support"


class DocStatus(str, Enum):
    CURRENT = "current"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


@dataclass(frozen=True)
class PolicyDocument:
    doc_id: str                 # unique per version, e.g. "OVD-0003-v2"
    policy_id: str               # stable across versions, e.g. "OVD-0003"
    category: Category
    title: str
    version: int
    valid_from: date
    valid_to: Optional[date]     # None means open-ended
    status: DocStatus
    supersedes_doc_id: Optional[str] = None


@dataclass(frozen=True)
class FactRecord:
    fact_id: str                 # unique, e.g. "OVD-0003-v2-F01"
    policy_id: str
    doc_id: str
    fact_key: str
    value: str                   # kept as string, the render layer formats it


# ---------------------------------------------------------------------------
# Controlled fact_key vocabulary per category.
# Each tuple is (fact_key, value_type). value_type is one of:
#   "currency"   - a monetary amount
#   "percentage" - a rate or fee expressed as a percentage
#   "days"       - a duration measured in days
#   "months"     - a duration measured in months
#   "hours"      - a duration measured in hours
#   "count"      - a plain integer count (not a duration or money)
#   "text"       - reserved for genuinely descriptive text values, not
#                  currently used by any fact_key below
# generate_facts.py must handle every one of these types explicitly, and
# must raise an error for any value_type not in this list.
# ---------------------------------------------------------------------------
FACT_KEYS_BY_CATEGORY: dict[Category, list[tuple[str, str]]] = {
    Category.CREDIT_CARDS: [
        ("purchase_apr", "percentage"),
        ("cash_advance_fee", "percentage"),
        ("late_payment_fee", "currency"),
        ("annual_fee", "currency"),
        ("foreign_transaction_fee", "percentage"),
    ],
    Category.PERSONAL_LOANS: [
        ("representative_apr", "percentage"),
        ("early_repayment_fee", "percentage"),
        ("missed_payment_fee", "currency"),
        ("max_loan_amount", "currency"),
        ("min_loan_term_months", "months"),
    ],
    Category.OVERDRAFTS: [
        ("overdraft_fee_cap", "currency"),
        ("arranged_overdraft_interest_rate", "percentage"),
        ("unarranged_overdraft_fee", "currency"),
        ("buffer_amount", "currency"),
    ],
    Category.SAVINGS_ACCOUNTS: [
        ("interest_rate_aer", "percentage"),
        ("min_opening_deposit", "currency"),
        ("withdrawal_notice_days", "days"),
        ("max_monthly_withdrawals", "count"),
    ],
    Category.CURRENT_ACCOUNTS: [
        ("monthly_account_fee", "currency"),
        ("free_overdraft_buffer", "currency"),
        ("card_replacement_fee", "currency"),
    ],
    Category.PAYMENT_DISPUTES: [
        ("dispute_response_days", "days"),
        ("provisional_credit_days", "days"),
        ("evidence_submission_days", "days"),
    ],
    Category.CHARGEBACKS: [
        ("chargeback_filing_window_days", "days"),
        ("merchant_response_days", "days"),
        ("max_chargeback_amount", "currency"),
    ],
    Category.FRAUD_REPORTING: [
        ("fraud_report_deadline_days", "days"),
        ("card_freeze_response_hours", "hours"),
        ("reimbursement_target_days", "days"),
    ],
    Category.COMPLAINTS: [
        ("acknowledgement_days", "days"),
        ("final_response_days", "days"),
        ("escalation_to_ombudsman_days", "days"),
    ],
    Category.VULNERABLE_CUSTOMER_SUPPORT: [
        ("priority_response_hours", "hours"),
        ("third_party_authority_processing_days", "days"),
        ("breathing_space_days", "days"),
    ],
}