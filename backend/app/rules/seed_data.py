"""The rule data, exactly as supplied for Stage 2.

Where a value or citation here differs from what the researched register found, the supplied value is stored AS GIVEN and the
difference is written in the rule's `conditions["review_note"]` so it travels with the rule and is visible in the audit pack.
Those notes are the work-list for the Chartered Accountant who verifies the library (register action A3). Nothing here is
marked verified: `verified_by` / `verified_on` stay empty until a person records the check.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from app.models import RuleSet  # noqa: F401  (kept so a typo in a kind name is caught by the model's CHECK)
from app.rules.library import INCOME_TAX_BLOCK_RATES, INCOME_TAX_PROVISIONS, SCHEDULE_II, RuleSpec, VersionSpec

ACT_1961 = "Income-tax Act, 1961"
ACT_2025 = "Income-tax Act, 2025"
RULES_1962 = "Income-tax Rules, 1962, Rule 5 and Appendix I"
RULES_2026 = "Income-tax Rules, 2026 (G.S.R. 198(E), 20 March 2026), Rule 25 and Appendix I"
SCHED_II_TEXT = "Companies Act, 2013, Schedule II (as amended by G.S.R. 627(E), 29 August 2014)"

V1_FROM, V1_TO = dt.date(2025, 4, 1), dt.date(2026, 3, 31)
V2_FROM = dt.date(2026, 4, 1)

URL_ACT_2025 = "https://www.incometaxindia.gov.in/documents/d/guest/income_tax_act_2025_as_amended_by_fa_act_2026-pdf"
URL_RULES_2026 = "https://www.incometaxindia.gov.in/w/appendix-i-1"
URL_SCHED_II = "https://resource.cdn.icai.org/41241research31047.pdf"


# ------------------------------------------------------------------------------------------------ 1. provisions ------
def _provisions_v1() -> tuple[RuleSpec, ...]:
    return (
        RuleSpec("BLOCK_WDV", f"{ACT_1961}, s.32(1)",
                 "Depreciation on the block of assets as a prescribed percentage of its written down value.",
                 conditions={"unit": "block"}),
        RuleSpec("HALF_RATE_180_DAYS", f"{ACT_1961}, s.32(1)",
                 "Half the prescribed rate where an asset is acquired in the year and put to use for less than 180 days.",
                 rate_pct=D("50"),
                 conditions={"applies_to": "prescribed_rate", "days_threshold": 180,
                             "test": "acquired_in_year_and_put_to_use_for_fewer_than_days_threshold"}),
        RuleSpec("ADDITIONAL_DEPRECIATION", f"{ACT_1961}, s.32(1)(iia)",
                 "Additional depreciation on new plant and machinery of manufacturing and power undertakings.",
                 rate_pct=D("20"), conditions={"base": "actual_cost"}),
        RuleSpec("CAPITAL_GAIN_BLOCK_CEASES", f"{ACT_1961}, s.50",
                 "Capital gains on a block of assets that ceases to exist; deemed short-term.",
                 conditions={"gain_character": "short_term"}),
        RuleSpec("BALANCING_CHARGE", f"{ACT_1961}, s.41(2)", "Balancing charge.",
                 conditions={"review_note": "Supplied as s.41(2). The register (Q4) did not verify this clause; confirm what s.41(2) "
                                            "covers in the 1961 Act before the engine relies on it."}),
    )


def _provisions_v2() -> tuple[RuleSpec, ...]:
    return (
        RuleSpec("BLOCK_WDV", f"{ACT_2025}, s.33(1)-33(2)",
                 "Depreciation on the block of assets as a prescribed percentage of its written down value.",
                 conditions={"unit": "block", "supersedes_citation": f"{ACT_1961}, s.32(1)",
                             "review_note": "Supplied as s.33(1)-33(2). The register found the block rule at s.33(3)(a) and the "
                                            "asset-wise power-undertaking rule at s.33(2); block WDV is defined in s.41(1)(c)."}),
        RuleSpec("HALF_RATE_180_DAYS", f"{ACT_2025}, s.33(4)",
                 "Half the prescribed rate where an asset is acquired in the year and put to use for less than 180 days.",
                 rate_pct=D("50"),
                 conditions={"applies_to": "prescribed_rate", "days_threshold": 180,
                             "test": "acquired_in_year_and_put_to_use_for_fewer_than_days_threshold",
                             "supersedes_citation": f"{ACT_1961}, s.32(1)"}),
        RuleSpec("SUCCESSION_PRO_RATA", f"{ACT_2025}, s.33(5)",
                 "Depreciation split pro rata by days of use on succession, amalgamation or demerger.",
                 conditions={"allocation": "days_of_use"}),
        RuleSpec("LEASED_BUILDING_CAPEX", f"{ACT_2025}, s.33(6)",
                 "Capital expenditure on a leased or occupied building not owned by the assessee is treated as an owned building."),
        RuleSpec("MANDATORY_ALLOWANCE", f"{ACT_2025}, s.33(7)",
                 "The allowance applies whether or not depreciation is claimed in the return."),
        RuleSpec("ADDITIONAL_DEPRECIATION", f"{ACT_2025}, s.33(8)-33(9)",
                 "Additional depreciation: 20% of actual cost; where used for under 180 days, 10% in the year and 10% in the next year.",
                 rate_pct=D("20"),
                 conditions={"base": "actual_cost",
                             "short_use": {"days_threshold": 180, "year_of_acquisition_pct": "10", "following_year_pct": "10"},
                             "supersedes_citation": f"{ACT_1961}, s.32(1)(iia)",
                             "review_note": "Ships and aircraft: the 2025 wording of s.33(8)(d) is ambiguous (register Q5). "
                                            "Engines must keep them excluded until a CA confirms."}),
        RuleSpec("UNABSORBED_DEPRECIATION", f"{ACT_2025}, s.33(11)",
                 "Unabsorbed depreciation is carried forward without time limit and is deemed actually allowed.",
                 conditions={"supersedes_citation": f"{ACT_1961}, s.32(2)",
                             "scope_note": "Needs the entity's profit figure; outside this module in v1 (register N24)."}),
        RuleSpec("CAPITAL_GAIN_BLOCK_CEASES", f"{ACT_2025}, s.74",
                 "Capital gains on depreciable assets, including a block that ceases to exist; deemed short-term.",
                 conditions={"gain_character": "short_term", "supersedes_citation": f"{ACT_1961}, s.50"}),
        RuleSpec("BALANCING_CHARGE", f"{ACT_2025}, s.41", "Balancing charge / written down value provisions.",
                 conditions={"supersedes_citation": f"{ACT_1961}, s.41(2)",
                             "review_note": "Supplied as s.41. The register found s.41 to be the WDV definition (s.41(1)(c) is the block "
                                            "formula); confirm which section carries the balancing charge."}),
    )


# ------------------------------------------------------------------------------------------------ 2. block rates -----
def _rates(rules_citation: str, appendix_prefix: str) -> tuple[RuleSpec, ...]:
    def r(code: str, rate: str, desc: str, ref: str, **cond) -> RuleSpec:
        return RuleSpec(code, rules_citation, desc, rate_pct=D(rate), conditions=cond or None,
                        appendix_ref=f"{appendix_prefix}{ref}")

    return (
        r("BLDG_RESIDENTIAL", "5", "Buildings mainly residential, other than hotels and boarding houses", "Part A, I(1)"),
        r("BLDG_OTHER", "10", "Buildings - commercial, general and factory (other buildings)", "Part A, I(2)"),
        r("BLDG_TEMPORARY", "40", "Buildings - purely temporary erections such as wooden structures", "Part A, I(4)"),
        r("FURNITURE", "10", "Furniture and fittings, including electrical fittings", "Part A, II"),
        r("PM_GENERAL", "15", "Plant and machinery - general", "Part A, III(1)"),
        r("PM_MOTOR_CAR_NON_HIRE", "15", "Motor cars not on hire", "Part A, III(2)(i)",
          date_window_not_modelled="30% for cars acquired 23 Aug 2019 to before 1 Apr 2020 and put to use before 1 Apr 2020"),
        r("PM_COMMERCIAL_VEHICLE_ON_HIRE", "30", "Motor buses, lorries and taxis used on hire", "Part A, III(3)(ii)",
          date_window_not_modelled="45% for the 23 Aug 2019 - 31 Mar 2020 window; 40% for the 2009 commercial-vehicle window"),
        r("PM_COMPUTERS_SOFTWARE", "40", "Computers including computer software", "Part A, III(5)"),
        r("PM_POLLUTION_RENEWABLE", "40", "Pollution control equipment and renewable energy devices", "Part A, III(3)(vi)-(viii), 7(xiii)",
          review_note="Supplied as one class; the Appendix lists air, water and solid-waste pollution control and renewable devices "
                      "as separate items, all at 40%."),
        r("SHIPS", "20", "Ships and vessels", "Part A, IV"),
        r("INTANGIBLES", "25", "Intangible assets - know-how, patents, copyrights, trademarks, licences, franchises", "Part B"),
    )


# ------------------------------------------------------------------------------------------------ 3. Schedule II ----
def _schedule_ii() -> tuple[RuleSpec, ...]:
    c = SCHED_II_TEXT

    def life(code: str, years: str, desc: str, ref: str, **cond) -> RuleSpec:
        return RuleSpec(code, c, desc, life_years=D(years), conditions=cond or None, appendix_ref=f"Part C, {ref}")

    return (
        RuleSpec("RESIDUAL_MAX", f"{c}, Part A, para 3(i)",
                 "Residual value shall not be more than 5% of original cost, unless justified by technical advice and disclosed.",
                 rate_pct=D("5"), appendix_ref="Part A, para 3(i)",
                 conditions={"review_note": "Supplied as 'Note 5'. In the amended Schedule II, Note 5 is omitted and the 5% limit "
                                            "sits in Part A, para 3(i); the citation uses para 3(i)."}),
        RuleSpec("SHIFT_SINGLE", f"{c}, Part C, Note 6", "Single shift: lives in Part C assume single-shift working.",
                 appendix_ref="Part C, Note 6", conditions={"multiplier": "1.0"}),
        RuleSpec("SHIFT_DOUBLE", f"{c}, Part C, Note 6", "Double shift: depreciation increases by 50% for that period.",
                 appendix_ref="Part C, Note 6",
                 conditions={"multiplier": "1.5", "not_for": "classes marked NESD (no extra shift depreciation)"}),
        RuleSpec("SHIFT_TRIPLE", f"{c}, Part C, Note 6", "Triple shift: depreciation at 100% extra for that period.",
                 appendix_ref="Part C, Note 6",
                 conditions={"multiplier": "2.0", "not_for": "classes marked NESD (no extra shift depreciation)"}),
        life("BLDG_RCC_NON_FACTORY", "60", "Buildings (other than factory buildings) - RCC frame structure", "I(a)"),
        life("BLDG_NON_RCC_NON_FACTORY", "30", "Buildings (other than factory buildings) - other than RCC frame", "I(b)"),
        life("BLDG_FACTORY", "30", "Factory buildings", "I(c)"),
        life("FENCES_WELLS_TUBEWELLS", "5", "Fences, wells, tube wells", "I(d)"),
        life("BLDG_TEMPORARY", "3", "Others including temporary structures", "I(e)"),
        life("PM_GENERAL", "15", "Plant and machinery - not covered under specific industries", "IV(i)(a)"),
        life("PM_CONTINUOUS_PROCESS", "25", "Continuous process plant (no special rate)", "IV(i)(b)", no_extra_shift_depreciation=True),
        life("FURNITURE", "10", "Furniture and fittings - general", "V(i)", no_extra_shift_depreciation=True),
        life("ELECTRICAL_INSTALLATIONS", "10", "Electrical installations and equipment", "XIV", no_extra_shift_depreciation=True),
        life("LAB_EQUIPMENT", "10", "Laboratory equipment - general", "XIII(i)", no_extra_shift_depreciation=True),
        life("MOTOR_CYCLES", "10", "Motor cycles, scooters and other mopeds", "VI.1", no_extra_shift_depreciation=True),
        life("MOTOR_VEHICLES_NON_HIRE", "8", "Motor buses, lorries and cars other than those used on hire", "VI.3",
             no_extra_shift_depreciation=True),
        life("VEHICLES_ON_HIRE", "6", "Motor buses, lorries, cars and taxis used on hire", "VI.2", no_extra_shift_depreciation=True),
        life("OFFICE_EQUIPMENT", "5", "Office equipment", "XI", no_extra_shift_depreciation=True),
        life("COMPUTERS_SERVERS_NETWORKS", "6", "Computers and data processing units - servers and networks", "XII(i)",
             no_extra_shift_depreciation=True),
        life("COMPUTERS_END_USER", "3", "Computers and data processing units - end-user devices (laptops, desktops)", "XII(ii)",
             no_extra_shift_depreciation=True),
        RuleSpec("INTANGIBLE_DEFAULT_REFERENCE", "Product default (not a Schedule II value). Intangibles follow Ind AS 38 / AS 26 "
                 "per Schedule II, Part A, para 3(ii).",
                 "Reference life of 3 years for an intangible asset; the real life comes from the contract or expected use.",
                 life_years=D("3"), appendix_ref="Part A, para 3(ii)",
                 conditions={"reference_only": True, "statutory_value": False,
                             "review_note": "Supplied as a 3-year default. Neither Schedule II nor Ind AS 38 prescribes 3 years; an "
                                            "intangible's life is its finite contractual or useful life. Treat any use of this as "
                                            "needing a written justification."}),
        RuleSpec("ROU_LEASE_TERM", "Ind AS 116, paras 31-32 (depreciate under Ind AS 16)",
                 "Right-of-use asset: depreciated over the lease term, or the underlying asset's life where ownership transfers or a "
                 "purchase option is reasonably certain. No Schedule II number applies.",
                 life_years=None, appendix_ref="Ind AS 116, paras 31-32",
                 conditions={"basis": "lease_term_or_underlying_asset_life", "statutory_value": False}),
    )


def all_versions() -> tuple[VersionSpec, ...]:
    return (
        VersionSpec(INCOME_TAX_PROVISIONS, "other", "Income-tax depreciation provisions (sections and their meaning)",
                    "Income-tax Act, 1961", V1_FROM, V1_TO, f"{ACT_1961} - depreciation provisions", None, _provisions_v1()),
        VersionSpec(INCOME_TAX_PROVISIONS, "other", "Income-tax depreciation provisions (sections and their meaning)",
                    "Income-tax Act, 2025", V2_FROM, None, f"{ACT_2025}, in force from 1 April 2026 - section 33, 41, 74",
                    URL_ACT_2025, _provisions_v2()),
        VersionSpec(INCOME_TAX_BLOCK_RATES, "tax_rate", "Income-tax depreciation rates by block of assets (% of WDV)",
                    "Income-tax Rules, 1962", V1_FROM, V1_TO, RULES_1962, None,
                    _rates(RULES_1962, "Appendix I (1962 Rules; item numbering not verified), ")),
        VersionSpec(INCOME_TAX_BLOCK_RATES, "tax_rate", "Income-tax depreciation rates by block of assets (% of WDV)",
                    "Income-tax Rules, 2026", V2_FROM, None, RULES_2026, URL_RULES_2026,
                    _rates(RULES_2026, "Appendix I, ")),
        VersionSpec(SCHEDULE_II, "schedule_ii_life", "Companies Act 2013, Schedule II - useful lives, residual value, shifts",
                    "Schedule II (amended 2014)", dt.date(2014, 4, 1), None, SCHED_II_TEXT, URL_SCHED_II, _schedule_ii()),
    )
