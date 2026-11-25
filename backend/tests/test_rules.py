"""Stage 2: the rule library - lookups by date, citations, immutability, Schedule II lives."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from app.models import AuditLog, RateRule, RuleSet, RuleVersion
from app.rules import library as lib
from app.rules.library import (
    INCOME_TAX_BLOCK_RATES,
    INCOME_TAX_PROVISIONS,
    SCHEDULE_II,
    RuleNotFoundError,
    RuleSpec,
    VersionSpec,
)
from app.rules.seed import SeedMismatchError, seed_rules
from tests.conftest import make_user
from tests.test_schema import fails

FY_2025_26 = dt.date(2025, 4, 1)  # reference date of tax year 2025-26 (assessed under the 1961 Act)
FY_2026_27 = dt.date(2026, 4, 1)  # reference date of tax year 2026-27 (assessed under the 2025 Act)


@pytest.fixture
def seeded(db):
    seed_rules(db)
    db.commit()  # release the savepoint so a later refused statement cannot undo the seed
    return db


# ============================================================================ lookups by date =====================
class TestVersionByDate:
    def test_first_day_of_version_1(self, seeded):
        assert lib.version_on(seeded, INCOME_TAX_PROVISIONS, dt.date(2025, 4, 1)).version_label == "Income-tax Act, 1961"

    def test_last_day_of_version_1(self, seeded):
        assert lib.version_on(seeded, INCOME_TAX_PROVISIONS, dt.date(2026, 3, 31)).version_label == "Income-tax Act, 1961"

    def test_first_day_of_version_2(self, seeded):
        assert lib.version_on(seeded, INCOME_TAX_PROVISIONS, dt.date(2026, 4, 1)).version_label == "Income-tax Act, 2025"

    def test_version_2_is_open_ended(self, seeded):
        version = lib.version_on(seeded, INCOME_TAX_PROVISIONS, dt.date(2040, 1, 1))
        assert version.version_label == "Income-tax Act, 2025" and version.effective_to is None

    def test_a_date_before_version_1_has_no_rule_rather_than_a_wrong_one(self, seeded):
        with pytest.raises(RuleNotFoundError, match="2025-03-31"):
            lib.version_on(seeded, INCOME_TAX_PROVISIONS, dt.date(2025, 3, 31))

    def test_block_rate_editions_follow_the_same_dates(self, seeded):
        assert lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, dt.date(2026, 3, 31)).version_label == "Income-tax Rules, 1962"
        assert lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, dt.date(2026, 4, 1)).version_label == "Income-tax Rules, 2026"

    def test_tax_year_reference_date(self):
        assert lib.tax_year_reference_date(2026) == dt.date(2026, 4, 1)

    def test_unknown_rule_set_and_class_are_reported(self, seeded):
        with pytest.raises(RuleNotFoundError):
            lib.version_on(seeded, "no_such_set", FY_2026_27)
        with pytest.raises(RuleNotFoundError, match="NOPE"):
            lib.rule(seeded, INCOME_TAX_BLOCK_RATES, "NOPE", FY_2026_27)

    def test_a_draft_version_is_never_used(self, seeded):
        """An edition that has not been sealed is invisible to lookups."""
        rule_set = lib.get_or_create_rule_set(seeded, "draft_only_set", "other", None)
        seeded.add(RuleVersion(rule_set_id=rule_set.id, version_label="Draft", effective_from=dt.date(2026, 4, 1), citation="draft"))
        seeded.flush()
        with pytest.raises(RuleNotFoundError):  # the draft exists and covers the date, but it is not sealed
            lib.version_on(seeded, "draft_only_set", dt.date(2026, 6, 1))

    def test_a_draft_that_overlaps_a_published_edition_is_refused(self, seeded):
        rule_set = seeded.scalars(select(RuleSet).where(RuleSet.code == INCOME_TAX_BLOCK_RATES)).one()
        message = fails(seeded, lambda: seeded.add(RuleVersion(
            rule_set_id=rule_set.id, version_label="Draft 2030", effective_from=dt.date(2030, 4, 1), citation="draft")))
        assert "ex_rule_version_no_overlap" in message


# ============================================================================ citation accuracy ===================
class TestCitations:
    V1 = {
        "BLOCK_WDV": "s.32(1)",
        "HALF_RATE_180_DAYS": "s.32(1)",
        "ADDITIONAL_DEPRECIATION": "s.32(1)(iia)",
        "CAPITAL_GAIN_BLOCK_CEASES": "s.50",
        "BALANCING_CHARGE": "s.41(2)",
    }
    V2 = {
        "BLOCK_WDV": "s.33(1)-33(2)",
        "HALF_RATE_180_DAYS": "s.33(4)",
        "SUCCESSION_PRO_RATA": "s.33(5)",
        "LEASED_BUILDING_CAPEX": "s.33(6)",
        "MANDATORY_ALLOWANCE": "s.33(7)",
        "ADDITIONAL_DEPRECIATION": "s.33(8)-33(9)",
        "UNABSORBED_DEPRECIATION": "s.33(11)",
        "CAPITAL_GAIN_BLOCK_CEASES": "s.74",
        "BALANCING_CHARGE": "s.41",
    }

    @pytest.mark.parametrize("code, section", sorted(V1.items()))
    def test_version_1_cites_the_1961_act(self, seeded, code, section):
        found = lib.provision(seeded, code, FY_2025_26)
        assert found.citation == f"Income-tax Act, 1961, {section}"
        assert "2025" not in found.citation

    @pytest.mark.parametrize("code, section", sorted(V2.items()))
    def test_version_2_cites_the_2025_act(self, seeded, code, section):
        found = lib.provision(seeded, code, FY_2026_27)
        assert found.citation == f"Income-tax Act, 2025, {section}"
        assert "1961" not in found.citation

    def test_version_2_has_no_stale_section_32_citation(self, seeded):
        """The spec's warning: every reference to section 32 is stale from 1 April 2026."""
        version = lib.version_on(seeded, INCOME_TAX_PROVISIONS, FY_2026_27)
        rows = seeded.scalars(select(RateRule).where(RateRule.rule_version_id == version.id)).all()
        assert rows
        for row in rows:
            assert "s.32" not in row.citation and "1961" not in row.citation, row.class_code

    def test_the_two_editions_have_the_expected_rule_codes(self, seeded):
        v1 = lib.version_on(seeded, INCOME_TAX_PROVISIONS, FY_2025_26)
        v2 = lib.version_on(seeded, INCOME_TAX_PROVISIONS, FY_2026_27)
        codes = lambda v: set(seeded.scalars(select(RateRule.class_code).where(RateRule.rule_version_id == v.id)))
        assert codes(v1) == set(self.V1)
        assert codes(v2) == set(self.V2)

    def test_new_sections_say_which_old_section_they_replace(self, seeded):
        assert lib.provision(seeded, "CAPITAL_GAIN_BLOCK_CEASES", FY_2026_27).conditions["supersedes_citation"] == \
            "Income-tax Act, 1961, s.50"
        assert lib.provision(seeded, "ADDITIONAL_DEPRECIATION", FY_2026_27).conditions["supersedes_citation"] == \
            "Income-tax Act, 1961, s.32(1)(iia)"
        assert lib.provision(seeded, "UNABSORBED_DEPRECIATION", FY_2026_27).conditions["supersedes_citation"] == \
            "Income-tax Act, 1961, s.32(2)"

    def test_180_day_and_additional_depreciation_numbers(self, seeded):
        for on in (FY_2025_26, FY_2026_27):
            half = lib.provision(seeded, "HALF_RATE_180_DAYS", on)
            assert half.rate_pct == D("50") and half.conditions["days_threshold"] == 180
        assert lib.provision(seeded, "ADDITIONAL_DEPRECIATION", FY_2025_26).rate_pct == D("20")
        v2 = lib.provision(seeded, "ADDITIONAL_DEPRECIATION", FY_2026_27)
        assert v2.rate_pct == D("20")
        assert v2.conditions["short_use"] == {"days_threshold": 180, "year_of_acquisition_pct": "10", "following_year_pct": "10"}

    def test_rate_editions_cite_the_right_rules(self, seeded):
        old = lib.rule(seeded, INCOME_TAX_BLOCK_RATES, "PM_GENERAL", FY_2025_26)
        new = lib.rule(seeded, INCOME_TAX_BLOCK_RATES, "PM_GENERAL", FY_2026_27)
        assert old.citation == "Income-tax Rules, 1962, Rule 5 and Appendix I"
        assert new.citation.startswith("Income-tax Rules, 2026") and "Rule 25" in new.citation
        assert new.appendix_ref == "Appendix I, Part A, III(1)"

    def test_the_library_does_not_claim_to_be_verified(self, seeded):
        """Honesty check: nothing is marked verified until a qualified person records it."""
        assert lib.rule(seeded, INCOME_TAX_BLOCK_RATES, "PM_GENERAL", FY_2026_27).verified is False

    def test_known_differences_from_the_research_are_flagged_on_the_rule(self, seeded):
        assert "review_note" in lib.provision(seeded, "BLOCK_WDV", FY_2026_27).conditions
        assert "review_note" in lib.provision(seeded, "BALANCING_CHARGE", FY_2026_27).conditions
        assert "Part A, para 3(i)" in lib.rule(seeded, SCHEDULE_II, "RESIDUAL_MAX", FY_2026_27).citation
        assert lib.rule(seeded, SCHEDULE_II, "INTANGIBLE_DEFAULT_REFERENCE", FY_2026_27).conditions["statutory_value"] is False


# ============================================================================ block rates =========================
BLOCK_RATES = {
    "BLDG_RESIDENTIAL": "5", "BLDG_OTHER": "10", "BLDG_TEMPORARY": "40", "FURNITURE": "10", "PM_GENERAL": "15",
    "PM_MOTOR_CAR_NON_HIRE": "15", "PM_COMMERCIAL_VEHICLE_ON_HIRE": "30", "PM_COMPUTERS_SOFTWARE": "40",
    "PM_POLLUTION_RENEWABLE": "40", "SHIPS": "20", "INTANGIBLES": "25",
}


class TestBlockRates:
    @pytest.mark.parametrize("on", [FY_2025_26, dt.date(2026, 3, 31), FY_2026_27, dt.date(2027, 3, 31)])
    @pytest.mark.parametrize("code, rate", sorted(BLOCK_RATES.items()))
    def test_every_rate_in_both_editions(self, seeded, code, rate, on):
        value = lib.block_rate(seeded, code, on)
        assert value == D(rate) and isinstance(value, D)

    def test_exactly_the_eleven_supplied_classes_exist_in_each_edition(self, seeded):
        for on in (FY_2025_26, FY_2026_27):
            version = lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, on)
            codes = set(seeded.scalars(select(RateRule.class_code).where(RateRule.rule_version_id == version.id)))
            assert codes == set(BLOCK_RATES)

    def test_date_windows_that_are_not_modelled_are_recorded_on_the_rule(self, seeded):
        car = lib.rule(seeded, INCOME_TAX_BLOCK_RATES, "PM_MOTOR_CAR_NON_HIRE", FY_2026_27)
        assert "30%" in car.conditions["date_window_not_modelled"]


# ============================================================================ Schedule II =========================
STANDARD_LIVES = {
    "BLDG_RCC_NON_FACTORY": "60", "BLDG_NON_RCC_NON_FACTORY": "30", "BLDG_FACTORY": "30", "FENCES_WELLS_TUBEWELLS": "5",
    "BLDG_TEMPORARY": "3", "PM_GENERAL": "15", "PM_CONTINUOUS_PROCESS": "25", "FURNITURE": "10",
    "ELECTRICAL_INSTALLATIONS": "10", "LAB_EQUIPMENT": "10", "MOTOR_CYCLES": "10", "MOTOR_VEHICLES_NON_HIRE": "8",
    "VEHICLES_ON_HIRE": "6", "OFFICE_EQUIPMENT": "5", "COMPUTERS_SERVERS_NETWORKS": "6", "COMPUTERS_END_USER": "3",
}


class TestScheduleII:
    @pytest.mark.parametrize("code, years", sorted(STANDARD_LIVES.items()))
    def test_standard_useful_lives(self, seeded, code, years):
        assert lib.standard_life(seeded, code, FY_2026_27) == D(years)

    def test_lives_are_the_same_in_a_prior_year(self, seeded):
        assert lib.standard_life(seeded, "PM_GENERAL", dt.date(2020, 4, 1)) == D("15")

    def test_residual_limit_is_five_percent(self, seeded):
        assert lib.residual_limit_pct(seeded, FY_2026_27) == D("5")

    @pytest.mark.parametrize("shifts, multiplier", [(1, "1.0"), (2, "1.5"), (3, "2.0")])
    def test_shift_multipliers(self, seeded, shifts, multiplier):
        assert lib.shift_multiplier(seeded, shifts, FY_2026_27) == D(multiplier)

    def test_four_shifts_is_not_a_thing(self, seeded):
        with pytest.raises(RuleNotFoundError):
            lib.shift_multiplier(seeded, 4, FY_2026_27)

    def test_continuous_process_plant_gets_no_extra_shift_depreciation(self, seeded):
        assert lib.rule(seeded, SCHEDULE_II, "PM_CONTINUOUS_PROCESS", FY_2026_27).conditions["no_extra_shift_depreciation"] is True

    def test_intangible_default_is_a_reference_not_a_statutory_value(self, seeded):
        found = lib.rule(seeded, SCHEDULE_II, "INTANGIBLE_DEFAULT_REFERENCE", FY_2026_27)
        assert found.life_years == D("3")
        assert found.conditions["reference_only"] is True

    def test_right_of_use_has_no_fixed_life(self, seeded):
        assert lib.standard_life(seeded, "ROU_LEASE_TERM", FY_2026_27) is None
        assert lib.rule(seeded, SCHEDULE_II, "ROU_LEASE_TERM", FY_2026_27).conditions["basis"] == "lease_term_or_underlying_asset_life"

    def test_standard_life_test_for_the_justification_rule(self, seeded):
        assert lib.is_standard_life(seeded, "PM_GENERAL", D("15"), FY_2026_27) is True
        assert lib.is_standard_life(seeded, "PM_GENERAL", D("12"), FY_2026_27) is False  # would need a justification
        assert lib.is_standard_life(seeded, "ROU_LEASE_TERM", D("5"), FY_2026_27) is False

    def test_unknown_asset_type_has_no_standard_life(self, seeded):
        with pytest.raises(RuleNotFoundError):
            lib.standard_life(seeded, "SPACESHIP", FY_2026_27)


# ============================================================================ immutability ========================
class TestImmutability:
    def test_a_published_rate_cannot_be_changed(self, seeded):
        rule_row = seeded.scalars(select(RateRule).where(RateRule.class_code == "PM_GENERAL")).first()
        assert "append-only" in fails(seeded, lambda: setattr(rule_row, "rate_pct", D("99")))

    def test_a_published_rate_cannot_be_deleted(self, seeded):
        assert "append-only" in fails(seeded, lambda: seeded.execute(text("DELETE FROM rate_rule")))

    def test_a_published_version_cannot_be_edited(self, seeded):
        version = lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, FY_2025_26)
        for column, value in (("citation", "forged"), ("version_label", "forged"), ("effective_from", dt.date(2020, 1, 1)),
                              ("source_url", "http://forged")):
            assert "never edited in place" in fails(seeded, lambda c=column, v=value: setattr(version, c, v)), column

    def test_a_published_version_cannot_be_deleted(self, seeded):
        version = lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, FY_2025_26)
        assert "cannot be deleted" in fails(seeded, lambda: seeded.delete(version))

    def test_an_old_end_date_cannot_be_moved(self, seeded):
        version = lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, FY_2025_26)
        assert "already set" in fails(seeded, lambda: setattr(version, "effective_to", dt.date(2030, 1, 1)))

    def test_a_sealed_version_takes_no_new_rules(self, seeded):
        version = lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, FY_2025_26)
        message = fails(seeded, lambda: seeded.add(RateRule(rule_version_id=version.id, class_code="SNEAKY",
                                                            rate_pct=D("1"), citation="x")))
        assert "is sealed" in message

    def test_a_sealed_version_cannot_be_unsealed_or_resealed(self, seeded):
        version = lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, FY_2025_26)
        assert "cannot be unsealed" in fails(seeded, lambda: setattr(version, "sealed_at", None))
        assert "cannot be unsealed" in fails(seeded, lambda: setattr(version, "sealed_at", dt.datetime.now(dt.timezone.utc)))

    def test_versions_of_one_set_cannot_overlap(self, seeded):
        rule_set = seeded.scalars(select(RuleSet).where(RuleSet.code == INCOME_TAX_BLOCK_RATES)).one()
        message = fails(seeded, lambda: seeded.add(RuleVersion(
            rule_set_id=rule_set.id, version_label="Overlapping", effective_from=dt.date(2026, 1, 1),
            effective_to=dt.date(2026, 12, 31), citation="x")))
        assert "ex_rule_version_no_overlap" in message

    def test_recording_who_verified_is_the_one_allowed_edit(self, seeded):
        version = lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, FY_2026_27)
        version.verified_by, version.verified_on = "A. Reviewer, CA", dt.date(2026, 12, 1)
        seeded.flush()
        assert lib.rule(seeded, INCOME_TAX_BLOCK_RATES, "PM_GENERAL", FY_2026_27).verified is True
        assert lib.rule(seeded, INCOME_TAX_BLOCK_RATES, "PM_GENERAL", FY_2025_26).verified is False  # other edition untouched

    def test_tampering_attempts_leave_every_lookup_unchanged(self, seeded):
        before = lib.block_rate(seeded, "PM_GENERAL", FY_2025_26)
        rule_row = seeded.scalars(select(RateRule).where(RateRule.class_code == "PM_GENERAL")).first()
        fails(seeded, lambda: setattr(rule_row, "rate_pct", D("99")))
        assert lib.block_rate(seeded, "PM_GENERAL", FY_2025_26) == before == D("15")


# ============================================================================ acceptance test 10 ==================
class TestPriorYearsRecomputeOnTheirOwnRules:
    """Acceptance test 10: 'a prior year recomputes on the rules that applied to it'."""

    def _publish_hypothetical_2027_rates(self, db):
        return lib.publish_version(db, VersionSpec(
            INCOME_TAX_BLOCK_RATES, "tax_rate", "x", "Hypothetical 2027 amendment", dt.date(2027, 4, 1), None,
            "Hypothetical Income-tax (Amendment) Rules, 2027 - test data only", None,
            (RuleSpec("PM_GENERAL", "Hypothetical Rules, 2027", rate_pct=D("17.5")),)))

    def test_a_new_edition_closes_the_old_open_end_and_leaves_old_years_alone(self, seeded):
        self._publish_hypothetical_2027_rates(seeded)
        seeded.flush()
        assert lib.block_rate(seeded, "PM_GENERAL", dt.date(2026, 4, 1)) == D("15")    # 2026-27 unchanged
        assert lib.block_rate(seeded, "PM_GENERAL", dt.date(2027, 3, 31)) == D("15")   # last day of the old edition
        assert lib.block_rate(seeded, "PM_GENERAL", dt.date(2027, 4, 1)) == D("17.5")  # first day of the new one
        assert lib.version_on(seeded, INCOME_TAX_BLOCK_RATES, FY_2026_27).effective_to == dt.date(2027, 3, 31)

    def test_a_1961_act_year_still_recomputes_on_the_1961_act_after_the_2025_act_arrives(self, seeded):
        assert lib.provision(seeded, "CAPITAL_GAIN_BLOCK_CEASES", FY_2025_26).citation.endswith("s.50")
        assert lib.provision(seeded, "CAPITAL_GAIN_BLOCK_CEASES", FY_2026_27).citation.endswith("s.74")


# ============================================================================ seeding =============================
class TestSeeding:
    def test_seed_creates_five_editions_then_is_a_no_op(self, db):
        first = seed_rules(db)
        assert len(first.created) == 5 and not first.skipped
        counts = {
            table: db.execute(text(f"SELECT count(*) FROM {table}")).scalar() for table in ("rule_set", "rule_version", "rate_rule")
        }
        second = seed_rules(db)
        assert not second.created and len(second.skipped) == 5
        again = {
            table: db.execute(text(f"SELECT count(*) FROM {table}")).scalar() for table in ("rule_set", "rule_version", "rate_rule")
        }
        assert counts == again == {"rule_set": 3, "rule_version": 5, "rate_rule": 5 + 9 + 11 + 11 + 22}

    def test_every_seeded_edition_is_sealed_and_unverified(self, seeded):
        versions = seeded.scalars(select(RuleVersion)).all()
        assert len(versions) == 5
        assert all(v.sealed_at is not None and v.verified_by is None for v in versions)

    def test_every_seeded_rule_has_a_citation(self, seeded):
        assert all(row.citation.strip() for row in seeded.scalars(select(RateRule)))

    def test_seed_refuses_to_silently_rewrite_an_edition(self, seeded):
        version = lib.version_on(seeded, INCOME_TAX_PROVISIONS, FY_2026_27)
        # simulate a different seed file by publishing a smaller edition under the same name in a throwaway set
        assert version.version_label == "Income-tax Act, 2025"
        from app.rules import seed as seed_module
        original = seed_module.all_versions
        try:
            trimmed = tuple(
                VersionSpec(v.set_code, v.set_kind, v.set_description, v.label, v.effective_from, v.effective_to, v.citation,
                            v.source_url, v.rules[:-1])
                for v in original()
            )
            seed_module.all_versions = lambda: trimmed
            with pytest.raises(SeedMismatchError):
                seed_rules(seeded)
        finally:
            seed_module.all_versions = original

    def test_seeding_is_audited(self, db):
        user = make_user(db)
        from app.db import set_audit_user
        set_audit_user(db, user.id)
        seed_rules(db)
        db.flush()
        inserted = db.scalars(select(AuditLog).where(AuditLog.table_name == "rate_rule", AuditLog.action == "INSERT")).all()
        assert len(inserted) == 5 + 9 + 11 + 11 + 22 and all(r.user_id == user.id for r in inserted)


# ============================================================================ API =================================
class TestRuleApi:
    def test_lookup_returns_the_rule_with_its_citation(self, client, seeded, preparer):
        response = client.get("/api/rules/it_block_rates/PM_GENERAL", params={"on": "2026-04-01"},
                              headers={"X-User-Id": str(preparer.id)})
        assert response.status_code == 200
        body = response.json()
        assert body["rate_pct"] == "15.0000" or D(body["rate_pct"]) == D("15")
        assert body["version_label"] == "Income-tax Rules, 2026" and "Rule 25" in body["citation"]
        assert body["verified"] is False

    def test_the_same_question_for_a_prior_year_gets_the_older_edition(self, client, seeded, preparer):
        response = client.get("/api/rules/it_block_rates/PM_GENERAL", params={"on": "2025-06-30"},
                              headers={"X-User-Id": str(preparer.id)})
        assert response.json()["version_label"] == "Income-tax Rules, 1962"

    def test_no_rule_for_the_date_is_a_404_and_login_is_required(self, client, seeded, preparer):
        headers = {"X-User-Id": str(preparer.id)}
        assert client.get("/api/rules/it_block_rates/PM_GENERAL", params={"on": "2020-01-01"}, headers=headers).status_code == 404
        assert client.get("/api/rules/it_block_rates/PM_GENERAL", params={"on": "2026-04-01"}).status_code == 401
