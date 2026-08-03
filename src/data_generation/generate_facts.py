"""
generate_facts.py

Generates the immutable clean facts table for the synthetic corpus.

Run once. Output is written to data/facts/clean/policy_facts.json and is
never edited again after this step. The document-rendering and
issue-injection scripts read this file, the runtime ingestion pipeline
never does.

Running this script twice without --force is refused, so the immutable
output cannot be silently overwritten.
"""

import argparse
import json
import random
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path

from src.data_generation.facts_schema import (
    Category,
    DocStatus,
    FactRecord,
    PolicyDocument,
    FACT_KEYS_BY_CATEGORY,
)

GENERATOR_VERSION = "1.0.0"
SEED = 42

OUTPUT_PATH = Path("data/facts/clean/policy_facts.json")

# Fixed reference date for the whole corpus. Every valid_from/valid_to in
# this file is computed relative to this constant, never to the machine's
# real-world date, so the corpus is identical on every run regardless of
# when it is generated. This value must be kept in sync with
# CORPUS_SNAPSHOT_DATE in the runtime config (src/config.py, added when
# the retrieval layer is built), so that eligibility filtering at query
# time treats the same documents as current that were current when the
# corpus was generated.
CORPUS_SNAPSHOT_DATE = date(2026, 1, 1)

POLICIES_PER_CATEGORY = 8
POLICIES_WITH_HISTORY_PER_CATEGORY = 3

# Number of facts deliberately changed between version 1 and version 2 of
# a policy that has history. This is a corpus-design constant, not an
# implementation detail, so it is named and reused in both generation and
# validation rather than hidden inside a function default.
V2_FACT_CHANGES = 2


# ---------------------------------------------------------------------------
# Per-fact_key generation rules.
# "choices": pick uniformly from a fixed, realistic set of values.
# "range": pick uniformly within (low, high), rounded to `decimals` places.
# Every fact_key defined in facts_schema.FACT_KEYS_BY_CATEGORY must have an
# entry here, checked by validate_corpus() before the corpus is written.
# ---------------------------------------------------------------------------
FACT_VALUE_RULES: dict[str, dict] = {
    # credit_cards
    "purchase_apr": {"kind": "range", "low": 18.9, "high": 29.9, "decimals": 1},
    "cash_advance_fee": {"kind": "range", "low": 2.5, "high": 5.0, "decimals": 1},
    "late_payment_fee": {"kind": "choices", "values": ["12.00", "15.00", "20.00"]},
    "annual_fee": {"kind": "choices", "values": ["0.00", "20.00", "50.00", "95.00"]},
    "foreign_transaction_fee": {"kind": "range", "low": 1.0, "high": 3.0, "decimals": 1},
    # personal_loans
    "representative_apr": {"kind": "range", "low": 3.9, "high": 19.9, "decimals": 1},
    "early_repayment_fee": {"kind": "range", "low": 0.5, "high": 2.0, "decimals": 1},
    "missed_payment_fee": {"kind": "choices", "values": ["15.00", "20.00", "25.00"]},
    "max_loan_amount": {"kind": "choices", "values": ["1000.00", "5000.00", "10000.00", "15000.00", "25000.00"]},
    "min_loan_term_months": {"kind": "choices", "values": ["6", "12", "24"]},
    # overdrafts
    "overdraft_fee_cap": {"kind": "choices", "values": ["20.00", "25.00", "30.00", "35.00"]},
    "arranged_overdraft_interest_rate": {"kind": "range", "low": 19.9, "high": 39.9, "decimals": 1},
    "unarranged_overdraft_fee": {"kind": "choices", "values": ["5.00", "8.00", "10.00"]},
    "buffer_amount": {"kind": "choices", "values": ["10.00", "20.00", "25.00", "30.00"]},
    # savings_accounts
    "interest_rate_aer": {"kind": "range", "low": 1.5, "high": 5.0, "decimals": 2},
    "min_opening_deposit": {"kind": "choices", "values": ["1.00", "10.00", "25.00", "50.00", "100.00"]},
    "withdrawal_notice_days": {"kind": "choices", "values": ["0", "30", "60", "90"]},
    "max_monthly_withdrawals": {"kind": "choices", "values": ["1", "2", "3", "4", "6"]},
    # current_accounts
    "monthly_account_fee": {"kind": "choices", "values": ["0.00", "2.00", "5.00", "10.00"]},
    "free_overdraft_buffer": {"kind": "choices", "values": ["0.00", "10.00", "20.00", "50.00"]},
    "card_replacement_fee": {"kind": "choices", "values": ["5.00", "8.00", "10.00"]},
    # payment_disputes
    "dispute_response_days": {"kind": "choices", "values": ["10", "15", "20"]},
    "provisional_credit_days": {"kind": "choices", "values": ["5", "10"]},
    "evidence_submission_days": {"kind": "choices", "values": ["7", "14", "21"]},
    # chargebacks
    "chargeback_filing_window_days": {"kind": "choices", "values": ["30", "60", "90", "120"]},
    "merchant_response_days": {"kind": "choices", "values": ["7", "14", "21"]},
    "max_chargeback_amount": {"kind": "choices", "values": ["100.00", "500.00", "1000.00", "5000.00"]},
    # fraud_reporting
    "fraud_report_deadline_days": {"kind": "choices", "values": ["30", "60", "90"]},
    "card_freeze_response_hours": {"kind": "choices", "values": ["1", "2", "4", "24"]},
    "reimbursement_target_days": {"kind": "choices", "values": ["10", "15", "30"]},
    # complaints
    "acknowledgement_days": {"kind": "choices", "values": ["3", "5"]},
    "final_response_days": {"kind": "choices", "values": ["15", "30", "40", "56"]},
    "escalation_to_ombudsman_days": {"kind": "choices", "values": ["180", "182"]},
    # vulnerable_customer_support
    "priority_response_hours": {"kind": "choices", "values": ["1", "2", "4"]},
    "third_party_authority_processing_days": {"kind": "choices", "values": ["5", "10", "15"]},
    "breathing_space_days": {"kind": "choices", "values": ["30", "60"]},
}


def generate_value(rng: random.Random, fact_key: str, value_type: str) -> str:
    if fact_key not in FACT_VALUE_RULES:
        raise ValueError(
            f"No generation rule defined for fact_key '{fact_key}'. "
            f"Add an entry to FACT_VALUE_RULES before generating the corpus."
        )
    rule = FACT_VALUE_RULES[fact_key]

    if value_type in ("currency", "percentage", "days", "months", "hours", "count"):
        if rule["kind"] == "choices":
            return rng.choice(rule["values"])
        if rule["kind"] == "range":
            raw = rng.uniform(rule["low"], rule["high"])
            decimals = rule["decimals"]
            return f"{raw:.{decimals}f}"
        raise ValueError(f"Unknown rule kind '{rule['kind']}' for fact_key '{fact_key}'.")

    if value_type == "text":
        # Reserved type, not currently used by any fact_key. Handled
        # explicitly so a future text-valued fact does not silently fall
        # through, but no fact_key exercises this branch today.
        if rule["kind"] == "choices":
            return rng.choice(rule["values"])
        raise ValueError(f"'text' fact_key '{fact_key}' must use a 'choices' rule.")

    raise ValueError(
        f"Unknown value_type '{value_type}' for fact_key '{fact_key}'. "
        f"Add handling for this type before generating the corpus."
    )


def generate_changed_value(
    rng: random.Random,
    fact_key: str,
    value_type: str,
    old_value: str,
) -> str:
    """
    Generates a value that is guaranteed to differ from the previous
    version's value.
    """
    for _ in range(100):
        new_value = generate_value(rng, fact_key, value_type)
        if new_value != old_value:
            return new_value

    raise RuntimeError(
        f"Could not generate a changed value for fact_key '{fact_key}' "
        f"after 100 attempts."
    )


def make_v1_facts(rng: random.Random, policy_id: str, doc_id: str, category: Category) -> list[FactRecord]:
    facts = []
    for i, (fact_key, value_type) in enumerate(FACT_KEYS_BY_CATEGORY[category], start=1):
        facts.append(
            FactRecord(
                fact_id=f"{doc_id}-F{i:02d}",
                policy_id=policy_id,
                doc_id=doc_id,
                fact_key=fact_key,
                value=generate_value(rng, fact_key, value_type),
            )
        )
    return facts


def make_v2_facts_from_v1(
    rng: random.Random,
    v1_facts: list[FactRecord],
    policy_id: str,
    doc_id_v2: str,
    category: Category,
    num_changes: int = V2_FACT_CHANGES,
) -> list[FactRecord]:
    """
    Derives version 2 facts from version 1 facts. Most values carry over
    unchanged, a small number are deliberately regenerated to represent a
    realistic policy revision. Every fact gets a new fact_id and doc_id
    regardless of whether its value changed, since fact_id identifies the
    specific document version, not just the value.
    """
    changed_keys = set(rng.sample(
        [f.fact_key for f in v1_facts],
        k=min(num_changes, len(v1_facts)),
    ))

    v2_facts = []
    for i, v1_fact in enumerate(v1_facts, start=1):
        if v1_fact.fact_key in changed_keys:
            value_type = dict(FACT_KEYS_BY_CATEGORY[category])[v1_fact.fact_key]
            value = generate_changed_value(
                rng=rng,
                fact_key=v1_fact.fact_key,
                value_type=value_type,
                old_value=v1_fact.value,
            )
        else:
            value = v1_fact.value
        v2_facts.append(
            FactRecord(
                fact_id=f"{doc_id_v2}-F{i:02d}",
                policy_id=policy_id,
                doc_id=doc_id_v2,
                fact_key=v1_fact.fact_key,
                value=value,
            )
        )
    return v2_facts


def make_title(category: Category, index: int) -> str:
    names = {
        Category.CREDIT_CARDS: "Credit Card Terms and Conditions",
        Category.PERSONAL_LOANS: "Personal Loan Agreement Terms",
        Category.OVERDRAFTS: "Overdraft Facility Terms",
        Category.SAVINGS_ACCOUNTS: "Savings Account Terms",
        Category.CURRENT_ACCOUNTS: "Current Account Terms",
        Category.PAYMENT_DISPUTES: "Payment Dispute Procedure",
        Category.CHARGEBACKS: "Chargeback Procedure",
        Category.FRAUD_REPORTING: "Fraud Reporting Procedure",
        Category.COMPLAINTS: "Complaints Handling Procedure",
        Category.VULNERABLE_CUSTOMER_SUPPORT: "Vulnerable Customer Support Guidance",
    }
    return f"{names[category]} ({index})"


def build_corpus(rng: random.Random) -> tuple[list[PolicyDocument], list[FactRecord]]:
    documents: list[PolicyDocument] = []
    facts: list[FactRecord] = []

    for category in Category:
        for p in range(1, POLICIES_PER_CATEGORY + 1):
            policy_id = f"{category.value[:3].upper()}-{p:04d}"
            title = make_title(category, p)
            has_history = p <= POLICIES_WITH_HISTORY_PER_CATEGORY

            if has_history:
                v1_from = CORPUS_SNAPSHOT_DATE - timedelta(days=730)
                v1_to = CORPUS_SNAPSHOT_DATE - timedelta(days=365)
                doc_id_v1 = f"{policy_id}-v1"
                documents.append(PolicyDocument(
                    doc_id=doc_id_v1, policy_id=policy_id, category=category,
                    title=title, version=1, valid_from=v1_from, valid_to=v1_to,
                    status=DocStatus.SUPERSEDED, supersedes_doc_id=None,
                ))
                v1_facts = make_v1_facts(rng, policy_id, doc_id_v1, category)
                facts.extend(v1_facts)

                v2_from = CORPUS_SNAPSHOT_DATE - timedelta(days=364)
                doc_id_v2 = f"{policy_id}-v2"
                documents.append(PolicyDocument(
                    doc_id=doc_id_v2, policy_id=policy_id, category=category,
                    title=title, version=2, valid_from=v2_from, valid_to=None,
                    status=DocStatus.CURRENT, supersedes_doc_id=doc_id_v1,
                ))
                facts.extend(make_v2_facts_from_v1(rng, v1_facts, policy_id, doc_id_v2, category))
            else:
                doc_id_v1 = f"{policy_id}-v1"
                documents.append(PolicyDocument(
                    doc_id=doc_id_v1, policy_id=policy_id, category=category,
                    title=title, version=1,
                    valid_from=CORPUS_SNAPSHOT_DATE - timedelta(days=180),
                    valid_to=None, status=DocStatus.CURRENT,
                    supersedes_doc_id=None,
                ))
                facts.extend(make_v1_facts(rng, policy_id, doc_id_v1, category))

    return documents, facts


def validate_corpus(documents: list[PolicyDocument], facts: list[FactRecord]) -> None:
    doc_ids = [d.doc_id for d in documents]
    if len(doc_ids) != len(set(doc_ids)):
        raise ValueError("Duplicate doc_id found in generated documents.")

    fact_ids = [f.fact_id for f in facts]
    if len(fact_ids) != len(set(fact_ids)):
        raise ValueError("Duplicate fact_id found in generated facts.")

    doc_by_id = {d.doc_id: d for d in documents}
    for f in facts:
        if f.doc_id not in doc_by_id:
            raise ValueError(f"Fact {f.fact_id} references unknown doc_id {f.doc_id}.")
        if f.policy_id != doc_by_id[f.doc_id].policy_id:
            raise ValueError(f"Fact {f.fact_id} policy_id does not match its document.")

    for d in documents:
        if d.status == DocStatus.SUPERSEDED and d.valid_to is None:
            raise ValueError(
                f"Superseded document {d.doc_id} must have a valid_to date."
            )

        if d.status == DocStatus.CURRENT and d.valid_to is not None:
            raise ValueError(
                f"Current document {d.doc_id} must have valid_to=None."
            )

        if d.valid_to is not None and d.valid_from > d.valid_to:
            raise ValueError(
                f"Document {d.doc_id} has valid_from after valid_to."
            )

        if d.version == 1 and d.supersedes_doc_id is not None:
            raise ValueError(
                f"Version 1 document {d.doc_id} must not supersede another document."
            )

        if d.version == 2:
            if d.status != DocStatus.CURRENT:
                raise ValueError(
                    f"Version 2 document {d.doc_id} must have current status."
                )

            expected_predecessor_id = f"{d.policy_id}-v1"

            if d.supersedes_doc_id != expected_predecessor_id:
                raise ValueError(
                    f"Document {d.doc_id} must supersede "
                    f"{expected_predecessor_id}, not {d.supersedes_doc_id}."
                )

            predecessor = doc_by_id.get(expected_predecessor_id)

            if predecessor is None:
                raise ValueError(
                    f"Document {d.doc_id} references missing predecessor "
                    f"{expected_predecessor_id}."
                )

            if predecessor.policy_id != d.policy_id:
                raise ValueError(
                    f"Document {d.doc_id} and its predecessor have "
                    f"different policy_id values."
                )

            if predecessor.version != 1:
                raise ValueError(
                    f"Predecessor {predecessor.doc_id} must be version 1."
                )

            if predecessor.status != DocStatus.SUPERSEDED:
                raise ValueError(
                    f"Predecessor {predecessor.doc_id} must be superseded."
                )

    for category in Category:
        category_documents = [
            d for d in documents if d.category == category
        ]

        policy_count = len({
            d.policy_id for d in category_documents
        })

        if policy_count != POLICIES_PER_CATEGORY:
            raise ValueError(
                f"Category {category.value} has {policy_count} distinct policies, "
                f"expected {POLICIES_PER_CATEGORY}."
            )

        document_count = len(category_documents)
        expected_document_count = (
            POLICIES_WITH_HISTORY_PER_CATEGORY * 2
            + POLICIES_PER_CATEGORY
            - POLICIES_WITH_HISTORY_PER_CATEGORY
        )

        if document_count != expected_document_count:
            raise ValueError(
                f"Category {category.value} has {document_count} documents, "
                f"expected {expected_document_count}."
            )

    expected_keys_by_category = {
        cat: {k for k, _ in keys} for cat, keys in FACT_KEYS_BY_CATEGORY.items()
    }
    facts_by_doc: dict[str, list[FactRecord]] = {}
    for f in facts:
        facts_by_doc.setdefault(f.doc_id, []).append(f)

    for d in documents:
        document_fact_keys = [
            fact.fact_key
            for fact in facts_by_doc.get(d.doc_id, [])
        ]

        if len(document_fact_keys) != len(set(document_fact_keys)):
            raise ValueError(
                f"Document {d.doc_id} contains duplicate fact_key values."
            )

        actual_keys = set(document_fact_keys)
        expected_keys = expected_keys_by_category[d.category]

        if actual_keys != expected_keys:
            raise ValueError(
                f"Document {d.doc_id} has fact_keys {actual_keys}, "
                f"expected {expected_keys}."
            )

    for d in documents:
        if d.version != 2:
            continue

        if d.supersedes_doc_id is None:
            raise ValueError(
                f"Version 2 document {d.doc_id} has no predecessor."
            )

        previous_facts = {
            fact.fact_key: fact.value
            for fact in facts_by_doc[d.supersedes_doc_id]
        }
        current_facts = {
            fact.fact_key: fact.value
            for fact in facts_by_doc[d.doc_id]
        }

        changed_keys = {
            fact_key
            for fact_key in current_facts
            if current_facts[fact_key] != previous_facts[fact_key]
        }

        if len(changed_keys) != V2_FACT_CHANGES:
            raise ValueError(
                f"Document {d.doc_id} changed {len(changed_keys)} facts, "
                f"expected exactly {V2_FACT_CHANGES}. "
                f"Changed keys: {sorted(changed_keys)}"
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--force",
        action="store_true",
        help="Development only: overwrite the existing clean facts file if present.",
    )
    args = parser.parse_args()

    if OUTPUT_PATH.exists() and not args.force:
        raise SystemExit(
            f"{OUTPUT_PATH} already exists and is treated as immutable. "
            f"Delete it manually or re-run with --force if a regeneration is genuinely intended."
        )

    rng = random.Random(SEED)
    documents, facts = build_corpus(rng)
    validate_corpus(documents, facts)

    payload = {
        "metadata": {
            "corpus_snapshot_date": CORPUS_SNAPSHOT_DATE.isoformat(),
            "seed": SEED,
            "generator_version": GENERATOR_VERSION,
            "policies_per_category": POLICIES_PER_CATEGORY,
            "policies_with_history_per_category": POLICIES_WITH_HISTORY_PER_CATEGORY,
            "v2_fact_changes": V2_FACT_CHANGES,
        },
        "documents": [
            {**asdict(d), "category": d.category.value, "status": d.status.value,
             "valid_from": d.valid_from.isoformat(),
             "valid_to": d.valid_to.isoformat() if d.valid_to else None}
            for d in documents
        ],
        "facts": [asdict(f) for f in facts],
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(f"Documents: {len(documents)}")
    print(f"Facts: {len(facts)}")
    print(f"Written to: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()