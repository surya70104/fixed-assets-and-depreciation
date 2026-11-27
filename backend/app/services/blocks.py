"""Income-tax blocks. A block belongs to one entity, one block class and one tax year.

At creation the block records which edition of the rate rules applies to its tax year (a 2025-26 block gets the 1962
Rules edition, a 2026-27 block the 2026 Rules edition) - this is how prior years stay on their own rules.
This module creates and edits blocks. `services/tax_block.py` computes additions, depreciation and closing WDV.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import ServiceError, not_found
from app.models import Block
from app.rules import library as rules
from app.rules.library import INCOME_TAX_BLOCK_RATES, RuleNotFoundError
from app.services.assets import get_entity


def create_block(
    db: Session, user_id: int | None, *, entity_id: int, block_class_code: str, tax_year_start: int,
    opening_wdv: Decimal, additional_dep_brought_forward: Decimal,
) -> Block:
    get_entity(db, entity_id)
    reference = rules.tax_year_reference_date(tax_year_start)
    try:
        rule = rules.rule(db, INCOME_TAX_BLOCK_RATES, block_class_code, reference)
        version = rules.version_on(db, INCOME_TAX_BLOCK_RATES, reference)
    except RuleNotFoundError as exc:
        raise ServiceError(422, str(exc)) from None
    block = Block(
        entity_id=entity_id, block_class_code=block_class_code, tax_year_start=tax_year_start, rate_pct=rule.rate_pct,
        rule_version_id=version.id, opening_wdv=opening_wdv, additional_dep_brought_forward=additional_dep_brought_forward,
        created_by=user_id,
    )
    db.add(block)
    try:
        db.flush()
    except IntegrityError:
        raise ServiceError(409, f"A {block_class_code} block already exists for tax year {tax_year_start}-"
                                f"{str(tax_year_start + 1)[-2:]} for this entity") from None
    db.refresh(block)  # show exactly what the database stored (two decimal places)
    return block


def get_block(db: Session, block_id: int) -> Block:
    block = db.get(Block, block_id)
    if block is None:
        raise not_found("Block", block_id)
    return block


def update_block(
    db: Session, block: Block, *, opening_wdv: Decimal | None, additional_dep_brought_forward: Decimal | None,
) -> Block:
    if block.closing_wdv is not None or block.depreciation is not None:
        raise ServiceError(409, "This block has already been computed; its opening figures can no longer be changed")
    if opening_wdv is not None:
        block.opening_wdv = opening_wdv
    if additional_dep_brought_forward is not None:
        block.additional_dep_brought_forward = additional_dep_brought_forward
    db.flush()
    db.refresh(block)
    return block
