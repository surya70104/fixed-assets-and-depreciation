# OAK Audit — Fixed Assets & Depreciation
# Unresolved Questions Register (Stage 0 follow-up)

Prepared: 25 November 2026. Status: **for review — no implementation started.**

## How to read this register

**Status meanings**
- **Resolved** — established from the statute/standard text (or an authoritative reproduction of it) and no judgement call remains for the user.
- **Proposed** — evidence found and a recommendation made, but it rests on a secondary source, needs a business decision, or needs a professional's sign-off. Safe to build *behind a setting*, not to hard-code.
- **Unresolved** — could not be reliably established. Nothing has been guessed.

**Question types:** Tax · Accounting · Legal/Regulatory · Software · Business.

**Source reliability tags** (used in every "Supporting source" line)
- **[P]** Official government/regulator page read directly.
- **[P-ICAI]** Statute or rule text as reproduced verbatim in an ICAI publication. Text is reliable; it may pre-date later amendments.
- **[S]** Secondary (law-firm, commentary, reproduction sites). Used only as a pointer, never as the sole basis for a rule.

**Important limits on this research**
- `incometaxindia.gov.in` and `mca.gov.in` block automated downloads (HTTP 403). The Income-tax Act 2025 text (as amended by the Finance Act 2026) and the MCA gazette PDFs therefore were **not** read directly. The Act text below is from the ICAI reprint of the Act as enacted; the Finance Act 2026 bill text was checked and does not appear to amend sections 33, 39, 41 or 74, but amendments made while it passed through Parliament were not checked.
- Nothing here is professional advice. Anything marked Proposed or Unresolved on a tax or legal point needs a qualified Chartered Accountant to confirm before rates or rules are seeded.

---

## Summary

| Status | Count | Questions |
|---|---|---|
| Resolved | 6 | Q1, Q4, Q8, Q9, N23, N24 (see note on Q1, Q4) |
| Proposed | 20 | Q2, Q3, Q5, Q6, Q7, Q10, Q11, Q12, Q13, Q14, Q17, Q18, N19, N20, N21, N22, N25, N26, N27, N28 |
| Unresolved | 2 | Q15, Q16 |

Q1 and Q4 are "Resolved" on the statute text; each carries a one-time check against the official consolidated PDF (action A1 at the end).

---

# Part 1 — The 18 questions from Stage 0

## Q1 — Block ceasing to exist, and the replacement for old section 50
- **Type:** Tax / Legal
- **Original question:** What happens when a block ceases to exist, and which section of the 2025 Act replaces old section 50?
- **Research findings:**
  - Section **74** of the Income-tax Act, 2025 replaces old section 50. Section **75** replaces old 50A.
  - **74(2):** if the consideration for transfer of assets in a block exceeds *(transfer expenses + opening WDV of the block + actual cost of assets added in the year)*, the excess is deemed **short-term capital gain**.
  - **74(3):** if the block **ceases to exist** because *all* its assets are transferred in the tax year, cost of acquisition = opening block WDV + actual cost of additions in the year, and the result is deemed short-term capital gain (a short-term capital **loss** is possible here).
  - Section **41(1)(c)** gives the block WDV formula: `[(A − D) + B − C] − E`, where **C is capped at (A − D) + B**. So a block's WDV can never go negative; the excess is the capital-gain situation in 74(2).
  - The Stage 0 statement that the section was unconfirmed is now closed. The spec's own citations are consistent with this.
- **Recommended decision:** Cite 74(2)/74(3)/75 and 41(1)(c) in the rule library. **Detect** both situations and raise a finding ("block ceased" / "consideration exceeds block"), but do **not** compute the capital gain in v1 (the spec excludes it as a tax-computation job). Cap deductions at `(A − D) + B` so the block WDV never goes negative.
- **Supporting source:** [P-ICAI] ICAI, *Income Tax Act, 2025 including Tabular Mapping vis-à-vis the Income-tax Act, 1961* — https://caalley.com/icaipub/dt/88381dtc-aps2500.pdf (sections 41, 74, 75). Cross-check [S] eztax.in summary of section 74. Act in force from **1 April 2026**.
- **Implementation impact:** `block` computation must cap the deduction line and emit a "capital gain event" flag/finding. New `finding` types: `BLOCK_CEASED`, `BLOCK_CONSIDERATION_EXCEEDS`. No capital-gain figure stored.
- **Status:** **Resolved** (pending action A1).

## Q2 — Depreciation rates and block classes
- **Type:** Tax
- **Original question:** What are the actual depreciation rates and block classes in the current Rules?
- **Research findings:**
  - The **Income-tax Rules, 2026** were notified as **Notification 22/2026, G.S.R. 198(E), 20 March 2026**, under section 533, in force from **1 April 2026**.
  - Depreciation is **Rule 25**; the rate table is **Appendix I** (Part A tangible, Part B intangible), a **single table with no tax-year columns**. Date dependence exists only inside certain lines (e.g. motor cars acquired 23 Aug 2019 – 31 Mar 2020).
  - Headline rates (% of block WDV): residential buildings 5; other buildings 10; temporary erections 40; furniture and fittings 10; general plant and machinery 15; motor cars (not on hire) 15; buses/lorries/taxis on hire 30; aeroplanes 40; computers incl. software 40; pollution-control, energy-saving, renewable and life-saving medical equipment 40; ships 20; intangibles 25.
  - Compared with the old Appendix I there are **no rate changes**; only renumbering and removal of obsolete 1998–2002 commercial-vehicle lines.
  - **Rule 25(2): 40% cap** on the section 33(3) allowance for domestic companies that opted for the concessional regimes (sections 199(3), 200(5), 201(2)), individuals/HUF/AOP/BOI under 202(1), and co-operative societies under 203(5)/204(2). This is a **new engine requirement not in the spec** (see N20).
  - **Appendix II** (actual-cost rates for power undertakings under 33(2)) final text was **not** read. 33(2) assets are depreciated asset-wise, not by block — out of the spec's scope.
- **Recommended decision:** Seed the rule library from Appendix I using the official page, with each line carrying its rule/appendix citation and `effective_from = 2026-04-01`. For tax years before 2026-27, the old Rule 5 / Appendix I (1961 Act) must be seeded separately from the old Rules (same rates, but a different citation). Do not seed Appendix II in v1. A CA must verify the seeded table against the gazette before go-live.
- **Supporting source:** [P] Rule 25 — https://www.incometaxindia.gov.in/w/rule-25-9 ; Appendix I (uploaded 5 May 2026) — https://www.incometaxindia.gov.in/w/appendix-i-1 ; notification page — https://www.incometaxindia.gov.in/w/notification-no.-22/2026-f.-no.-370142/41/2025-tpl-/-g.s.r.-198-e- . [S] draft Appendix I PDF (taxguru) matches the final rates. *Caveat:* the Rule 25 page shows an upload date of 8 Jan 2026 (before notification); it is likely identical to the notified text but was not compared to the gazette. Later amendments (G.S.R. 241(E), 646(E), 656(E)) are not reported to touch Rule 25 — not verified.
- **Implementation impact:** `rate_rule` needs: block class code, rate %, appendix line reference, **eligibility conditions** (acquisition-date window, on-hire flag), `effective_from/to`, `source_url`, `rule_version`. Asset-to-block mapping depends on asset attributes, not only class (see N21). Prior-year recomputation requires the 1961-era table to be seeded too.
- **Status:** **Proposed** (rates found in a primary page; gazette comparison and Appendix II outstanding).

## Q3 — Schedule II useful-life table
- **Type:** Accounting / Legal
- **Original question:** What are the Schedule II useful-life values (needed to flag "non-standard" lives)?
- **Research findings:**
  - Headline Part C values (years): buildings RCC frame 60, non-RCC 30, factory 30, fences/wells/tube wells 5, others/temporary 3; bridges/culverts 30; roads 10/5/3; general plant and machinery 15; continuous-process plant 25; furniture 10 (8 for hotels/schools/libraries); motor cycles 10; hire vehicles 6; other buses/cars/lorries 8; electric vehicles 8; ships and aircraft as listed (aircraft 20); office equipment 5; servers/networks 6; end-user computing devices 3; laboratory equipment 10/5; electrical installations 10; hydraulic works/pipelines 15.
  - Part C Note 6: lives assume single-shift working; double shift +50% depreciation for that period, triple shift 100% (except classes marked NESD).
  - **Industry-specific plant and machinery** lives (film, glass, mines, telecom, oil and gas, power, steel, non-ferrous, medical, pharma/chemicals, civil construction, salt works) were **not** reliably extracted (garbled text).
  - **Not established:** an explicit rule for assets not listed in Part C. The only text is Part A para 3(i): choose a life with justification.
  - Part B para 4: a useful life or residual value **notified by a regulator or the Central Government** overrides the Schedule.
- **Recommended decision:** Seed the headline classes now. Mark industry-specific lines as **"not seeded — enter from gazette"** so the tool never silently uses a wrong life. For unlisted assets, require the user to enter a life **and** justification (treated as a non-standard life, per Q8). Support shift uplift as an optional input. Support regulator-notified lives as an override rule type.
- **Supporting source:** [P-ICAI] ICAI Guidance Note on Schedule II (GN(A)35, Feb 2016), Annexure — https://resource.cdn.icai.org/41241research31047.pdf (quotes the **amended** Schedule II, G.S.R. 627(E) of 29 Aug 2014, effective financial years beginning on or after 1 Apr 2014). The original 2014 copy at ca2013.com is superseded in part — do not use it.
- **Implementation impact:** Schedule II lives live in the same versioned rule library (`rule_set = schedule_ii`). `asset_basis` gets a `life_source` (`schedule_ii_standard | custom | regulator_notified`) and `shift_factor`. The "standard life" lookup is by (Part C class, sub-class).
- **Status:** **Proposed** (headline values high-confidence; industry-specific values outstanding — action A4).

## Q4 — Accuracy of the spec's section citations
- **Type:** Legal / Tax
- **Original question:** The spec's 2025-Act citations came from commentary. Are they correct?
- **Research findings:** Verified against the Act text: **33(4)** 180-day half-rate ✔; **33(5)** pro-rata by days of use on succession/amalgamation/demerger ✔; **33(6)** capex on leased building treated as owned building ✔; **33(7)** applies whether or not claimed ✔; **33(8)** and **33(9)** additional depreciation ✔ (33(8) conditions, 33(9) amount: 20%; or 10% + 10% next year if used under 180 days); **33(11)** unabsorbed depreciation carry-forward ✔. Related: 33(3)(a) block depreciation; 33(2) power-undertaking asset-wise depreciation; 33(10) balancing allowance (only for 33(2) assets); 33(12)(d) WDV of block per 41(1)(c); block of assets defined at **2(17)**; actual cost **section 39**; WDV **section 41**.
  Concordance old → new: 32→33; 32(1)(ii)→33(3)(a); 32(1)(iia)→33(8)/(9); 32(2)→33(11); 43(1)→39; 43(6)→41; 50→74; 50A→75; 2(11)→2(17). Clause-level mapping is inferred from content; ICAI's table is section-level.
- **Recommended decision:** Adopt the citations above in the rule library. Treat clause-level concordance as "verified by content" until a CA confirms.
- **Supporting source:** [P-ICAI] https://caalley.com/icaipub/dt/88381dtc-aps2500.pdf . Finance Bill 2026 gazette text https://egazette.gov.in/WriteReadData/2026/269757.pdf does not amend sections 33, 39, 41, 74.
- **Implementation impact:** Each rule row stores `citation` (e.g. "Income-tax Act 2025, s.33(4)") and `old_citation` (e.g. "Income-tax Act 1961, s.32(1)(ii), proviso") so earlier years show the section that applied to them.
- **Status:** **Resolved** (pending action A1).

## Q5 — Additional depreciation mechanics
- **Type:** Tax
- **Original question:** What are the carry-over mechanics and exclusions for the 10% + 10% additional depreciation?
- **Research findings:**
  - 33(8) conditions: assessee is in manufacture/production or in power generation/transmission/distribution; acquires and installs new machinery or plant; first put to use by the assessee; **not** previously used by another person in or outside India; not installed in office premises or residential accommodation (including guest houses); not an office appliance or road transport vehicle; not an asset whose whole cost is allowed as a deduction in one year.
  - 33(9): **20% of actual cost** in the year of acquisition and use; if used for **fewer than 180 days**, **10% in that year and the remaining 10% in the next tax year**.
  - It is in the **Act**, not the Rules.
  - **Ambiguity found:** old 32(1)(iia) excluded ships and aircraft outright. In 33(8) the words "(not being a ship or an aircraft)" appear only inside clause (d), so a literal reading could differ. No CBDT clarification found.
- **Recommended decision:** Implement 33(8)/(9) as written. Treat **ships and aircraft as excluded** (conservative) with a visible flag; ask the CA to confirm. Model the deferred 10% as an **asset-level entitlement on actual cost**, not on WDV — it is a separate schedule row (`additional_dep_claim`: asset, tax year, percentage, amount, source_year).
- **Supporting source:** [P] https://www.incometaxindia.gov.in/w/section-33-180 and [P-ICAI] ICAI reprint (above).
- **Implementation impact:** Needs the asset's tax **actual cost** (see N22) and a small carried-forward schedule. This is **not** a tax WDV on the asset, so acceptance test 1 still holds, but the point should be stated explicitly in the design to avoid confusion. It also depends on whether the entity is under a concessional regime (Q2/N20) — whether additional depreciation is available there is **not established**.
- **Status:** **Proposed**.

## Q6 — Depreciation start/stop convention
- **Type:** Accounting / Business
- **Original question:** Daily, monthly or year-start? What happens in the year of disposal?
- **Research findings:**
  - Schedule II Part C **Note 2**: where an asset is added or sold/discarded/demolished/destroyed during the year, depreciation is calculated **pro rata from the date of addition, or up to the date of sale**. The text does **not** say "days".
  - ICAI GN para 59 permits grouping additions and disposals into periods (15 days, a month, a quarter) **if the effect is not material**.
  - ICAI EAC opinion (Vol. 37, Query 12) and Ind AS 16 para 55: depreciation begins when the asset is **available for use** (location and condition capable of operating as intended), not when it is actually used.
  - Ind AS 16 para 55: depreciation does not stop when idle; it ceases on the earlier of held-for-sale classification and derecognition.
  - **Tax** convention is different: the block is depreciated on the closing block WDV, with only the 180-day split (no pro-rata).
- **Recommended decision:** Make the convention an **entity-level policy**: `exact_days` (default), `monthly`, `quarterly`. Start date = "available for use", stored separately from "put to use" (needed for the tax test) — the spec's three dates become four distinct fields: invoice, delivery, **available for use (books)**, **put to use (tax)**.
- **Supporting source:** [P-ICAI] ICAI GN para 59 — https://resource.cdn.icai.org/41241research31047.pdf ; ICAI EAC Query 12, Vol. 37 — https://eacopinion.icai.org/html/37/12.pdf ; Ind AS 16 [S] https://ca2013.com/indian-accounting-standard-ind-16/ .
- **Implementation impact:** `asset` needs `available_for_use_on` in addition to `put_to_use_on`; `asset_basis` stores the convention used; engine takes a convention parameter. Tests must cover each convention.
- **Status:** **Proposed**.

## Q7 — Ind AS vs AS: which framework applies
- **Type:** Accounting / Legal
- **Original question:** How does the system decide whether an entity uses Ind AS 16 or AS 10?
- **Research findings:**
  - Companies (Indian Accounting Standards) Rules, 2015, Rule 4: Ind AS is **voluntary** for any company; **mandatory** for listed or in-process-of-listing companies (net worth ≥ ₹500 crore from 1 Apr 2016; below that from 1 Apr 2017), for **unlisted companies with net worth ≥ ₹250 crore**, and for holding/subsidiary/JV/associate companies of those. SME-exchange/ITP-only listing is carved out. Net worth is measured on standalone statements (sub-rule (2)).
  - Other companies use the **Companies (Accounting Standards) Rules, 2021** (AS 1–5, 7, 9–29; AS 6 and AS 8 are not in the list).
  - Banks, NBFCs and insurers follow separate roadmaps.
  - **Not established:** whether an Ind AS company must still use the Part C lives (Schedule II has no Ind AS carve-out; Ind AS 16 requires its own estimate). The spec's mention of "AS 10" was not verified against the 2021 Rules.
- **Recommended decision:** Store `framework` (`ind_as | as | voluntary_ind_as`) as an **entity attribute set by the user**, not computed from net worth (net worth is measured at specific dates and is the client's/auditor's determination). Show a hint if listed. Do not assert that Part C lives are mandatory for Ind AS companies; treat them as the **default reference life** with the justification control (Q8) applying uniformly.
- **Supporting source:** [S] Rule 4 reproduction — https://ca2013.com/rule/rule-4-companies-indian-accounting-standards-rules-2015-2/ ; AS Rules 2021 — https://ca2013.com/rule/9-9-3-companies-accounting-standards-rules-2021-2/ . MCA gazette PDFs not readable (403). No later amendment of the ₹250/₹500 crore figures was found.
- **Implementation impact:** `entity.framework` drives which basis rows exist (`ind_as` basis only for Ind AS entities), the Schedule III division (I vs II) and CARO wording.
- **Status:** **Proposed** (sub-question on Part C lives for Ind AS companies is **Unresolved**; ask the CA).

## Q8 — Residual value above 5%, and non-standard lives
- **Type:** Accounting / Legal
- **Original question:** What happens where residual value is above 5%?
- **Research findings:** Schedule II Part A para 3(i) (as amended by G.S.R. 627(E)): "The useful life of an asset shall **not ordinarily** be different from the useful life specified in Part C and the residual value … shall **not be more than five per cent** of the original cost." Proviso: where a company adopts a different life or a residual value different from the limit, the financial statements **shall disclose the difference and provide justification duly supported by technical advice**. ICAI reads 5% as indicative; a residual of 5% or less needs no disclosure. Part C Note 3 requires disclosure of the methods and of the lives if different from the Schedule.
- **Recommended decision:** Raise a **defect** when (a) life ≠ the Part C life and justification is empty, or (b) residual > 5% and justification is empty. Residual ≤ 5% needs no justification. This matches acceptance test 5.
- **Supporting source:** [P-ICAI] ICAI GN paras 7, 9, 15, 63 — https://resource.cdn.icai.org/41241research31047.pdf .
- **Implementation impact:** `asset_basis.life_justification`, `residual_justification`, both checked by a validation rule; `finding` type `NON_STANDARD_LIFE_NO_JUSTIFICATION`.
- **Status:** **Resolved**.

## Q9 — Component threshold
- **Type:** Accounting / Business
- **Original question:** Who sets the component threshold, and does it differ by class?
- **Research findings:** Schedule II Part C Note 4(a): where the cost of a part is **significant** to total cost **and** its useful life differs from the rest, that part's life is determined separately (mandatory for periods beginning on or after 1 Apr 2015 per Note 4(b)). **No numeric threshold exists** in the Schedule. ICAI GN para 49 expects the company to set its own: threshold as a percentage of cost, proportion of useful life, and the impact on total depreciation. Para 55: a part needs separate depreciation only if it has both significant cost and a different life. Para 52: no componentisation needed if the carrying amount is at or below residual value. Para 58: a materiality-based policy of fully depreciating small items in the year of purchase is allowed. Ind AS 16 paras 43 and 47: significant parts must be depreciated separately; others may be.
- **Recommended decision:** Threshold is a **firm/entity setting**, by asset class: (i) minimum asset cost that triggers the assessment, and (ii) the percentage-of-cost test the entity applies. **No default threshold is seeded** — go-live requires one, matching the spec's "firm-set threshold". Keep the three states exactly as in the spec, plus a recorded **basis** text for "assessed, not significant".
- **Supporting source:** [P-ICAI] ICAI GN paras 48–58 — https://resource.cdn.icai.org/41241research31047.pdf ; Ind AS 16 [S] https://ca2013.com/indian-accounting-standard-ind-16/ .
- **Implementation impact:** `component_policy` (entity, class, cost_threshold, pct_threshold, effective_from) and `component_assessment` (asset, state, basis, assessed_by, assessed_on). Validation: an asset above threshold cannot be saved/approved without a state (acceptance test 4). Component cost allocation hierarchy (vendor split, expert split, fair value, replacement cost) is recorded as a field, not computed.
- **Status:** **Resolved** (as a design decision; the numbers are the client's).

## Q10 — CARO applicability and the "small company" definition
- **Type:** Legal / Regulatory
- **Original question:** Which companies are exempt, and what are the current thresholds?
- **Research findings:**
  - CARO 2020 (S.O. 849(E), 25 Feb 2020) applies to every company **except**: banking and insurance companies; section 8 companies; **One Person Companies** and **small companies**; and a **private company** (not a holding/subsidiary of a public company) with paid-up capital plus reserves ≤ ₹1 crore **and** bank/FI borrowings ≤ ₹1 crore **and** total revenue ≤ ₹10 crore (all cumulative). It does not apply to the auditor's report on consolidated statements except clause (xxi). Status is tested at the balance sheet date.
  - **Small company** (section 2(85)) thresholds were raised by **MCA notification G.S.R. 880(E), 1 Dec 2025** to **paid-up capital ≤ ₹10 crore and turnover ≤ ₹100 crore** (previously ₹4 crore / ₹40 crore). This is from secondary sources only; the gazette PDF was not read.
  - **Not established:** the first financial year to which the new limits apply for CARO (commentators flag it as open); whether the private-company thresholds (₹1 crore / ₹1 crore / ₹10 crore) changed after 2022; whether a 2026 proposal for ₹20 crore / ₹200 crore was enacted.
- **Recommended decision:** Store `caro_applicable` on the entity as a **user-confirmed** flag (with a note on the basis) rather than computing it. Keep the thresholds in the rule library with effective dates so a hint can be shown. The CARO pack for an exempt entity is blocked with a message.
- **Supporting source:** [P-ICAI] ICAI GN on CARO 2020 (Revised 2022), Appendix I — https://resource.cdn.icai.org/70956aasb56965.pdf ; [S] small-company change — https://www.scconline.com/blog/post/2025/12/02/mca-notified-expansion-threshold-limit-small-companies-2025-compliance-update-scctimes/ .
- **Implementation impact:** `entity.caro_status` (applicable | exempt + reason), `entity.small_company_basis`. No calculation depends on it except gating the CARO output.
- **Status:** **Proposed** (action A2: check the MCA gazette for G.S.R. 880(E)).

## Q11 — Revaluation 10% test
- **Type:** Accounting / Legal
- **Original question:** How is the 10% test defined? Is it by class on net carrying value?
- **Research findings:** CARO 3(i)(d): whether the company revalued its PPE (**including Right-of-Use assets**) or intangibles during the year, whether based on a **Registered Valuer**, and the **amount of change if 10% or more in the aggregate of the net carrying value of each class**. Tested **class by class**. Upward and downward both count. ICAI excludes from "revaluation": Ind AS first-time-adoption fair valuation, remeasurements, and ROU changes from lease modification. Ind AS 16 para 36: revaluing one item means revaluing its **entire class**. Ind AS 38 revaluation needs an **active market** (paras 72, 75).
  **Not established:** whether the base is **opening or closing** net carrying value.
- **Recommended decision:** Compute and show the percentage on **both** opening and closing net carrying value per class, and trigger the CARO line if **either** reaches 10%, labelled so the auditor chooses. Do not pick a basis silently. Record the valuer (name, registration), date, and whether a Registered Valuer was used.
- **Supporting source:** [P-ICAI] CARO GN paras 45 and Appendix I — https://resource.cdn.icai.org/70956aasb56965.pdf ; Ind AS 16/38 [S] ca2013.com links above.
- **Implementation impact:** `asset_event` of type `revalue` carries valuer fields and a class; a class-level view sums revaluation change ÷ net carrying value. A "class fully revalued" check is run (a single revalued item without the rest of the class is raised as a finding).
- **Status:** **Proposed**.

## Q12 — Intangible assets
- **Type:** Accounting
- **Original question:** How are intangibles treated (Ind AS 38 / AS 26)?
- **Research findings:** Schedule II Part A para 3(ii): for intangibles, **the applicable accounting standards apply** (Ind AS 38 / AS 26), except toll roads under BOT/BOOT/PPP arrangements, which have a prescribed revenue-based amortisation. Ind AS 38: amortisation starts when available for use (para 97); period and method reviewed at least each year-end (para 104); revaluation only with an active market (paras 72, 75, 81). **Tax:** intangibles in Part B of Appendix I at **25%** (know-how, patents, copyrights, trademarks, licences, franchises, similar rights; goodwill excluded). CARO 3(i)(a)(B) requires proper records of intangibles; 3(i)(d) and Schedule III cover revaluation and "intangible assets under development" ageing.
  Residual value norms for intangibles and the toll-road formula were not researched in detail.
- **Recommended decision:** Add `asset_kind` (`tangible | intangible | rou | investment_property`) to the asset class master. Intangibles use their own life (with justification) and have their own block class at 25%. Toll-road amortisation is **out of v1** (note it). Intangibles under development get ageing like CWIP.
- **Supporting source:** [P-ICAI] ICAI GN Annexure (Schedule II) and CARO GN; [S] Ind AS 38 — https://ca2013.com/indian-accounting-standard-ind-38/ ; Appendix I Part B [P].
- **Implementation impact:** New column on `asset_class`; `cwip` table gets a `kind` (`ppe | intangible`) to produce both ageing tables.
- **Status:** **Proposed**.

## Q13 — Right-of-use (ROU) assets
- **Type:** Accounting
- **Original question:** What must the register hold for ROU assets?
- **Research findings:** CARO 3(i)(d) explicitly includes ROU assets. Ind AS 116 para 47: a lessee presents ROU assets separately in the balance sheet **or** in the notes; if not separate, they are included in the same line as the underlying owned assets, with disclosure. Paras 31–32: depreciate under Ind AS 16 — over the underlying asset's life if ownership transfers or a purchase option is reasonably certain, otherwise over the shorter of the ROU's life and the lease term. **Not established:** the exact Schedule III Division II wording on ROU presentation.
- **Recommended decision:** Hold ROU assets as `asset_kind = rou`, with cost, depreciation, additions, deletions and remeasurement amounts **supplied by the future lease module or by manual entry**. No lease liability or discount-rate logic in v1 (spec exclusion). ROU assets get no tax block (tax follows the owned/leased treatment elsewhere).
- **Supporting source:** [S] Ind AS 116 — https://ca2013.com/?p=34586 ; [P-ICAI] CARO text.
- **Implementation impact:** The PPE note and CARO (d) include `rou` lines; ROU has no block mapping, so the deferred tax bridge needs a rule for them (action: ask CA).
- **Status:** **Proposed**.

## Q14 — Opening balances for existing clients
- **Type:** Software / Business
- **Original question:** How do existing balances come in?
- **Research findings:** Software decision, but the legal anchors are: block opening WDV is `A − D` from the prior tax year (41(1)(c)); book carrying amounts come from the prior audited statements; ICAI GN para 41 lists what a register needs (cost, date available for use, depreciation, etc.).
- **Recommended decision:** Add an **`opening` event type** (dated, with per-basis opening cost, accumulated depreciation, and the tax-year it applies from) and a separate **block opening WDV** entry per class/tax year, both with an evidence reference. This is a **small extension of the spec's event list**, so it needs your approval. Import is by template CSV with a validation report; nothing is imported silently.
- **Supporting source:** Software design; legal anchor [P-ICAI] 41(1)(c).
- **Implementation impact:** `asset_event.type` gets `opening`; a `block_opening` table or flag; import tool in Stage 3 or a later stage.
- **Status:** **Proposed** (needs your approval to extend the event list).

## Q15 — Financial Spine / locked Trial Balance contract
- **Type:** Software / Business
- **Original question:** What is the integration contract, and what technology does the Spine use?
- **Research findings:** None possible. The Financial Spine is an internal project and I have not read it; no external source applies.
- **Recommended decision:** Do not guess. Define a **narrow read-only adapter interface** (get locked TB snapshot id/hash/period; list accounts with balances; account-to-class mapping lookup) and build against fixture data until you supply the real contract. Reconciliation must refuse an unlocked TB.
- **Supporting source:** None.
- **Implementation impact:** Stage 6 cannot be completed against reality until this is answered. `recon_run` stores `tb_snapshot_ref`.
- **Status:** **Unresolved** (needs you).

## Q16 — Sharing the rule library with the Compliance Calendar
- **Type:** Software / Business
- **Original question:** Share the Compliance Calendar's library or build a compatible one?
- **Research findings:** None possible; I have not seen that project.
- **Recommended decision:** Build a self-contained rule library with a documented schema (`rule_set`, `rule_version`, `effective_from`, `effective_to`, `citation`, `source_url`, `source_document`, `verified_by`, `verified_on`) so it can later be exported or merged. Do not read or modify the Compliance Calendar project without your permission.
- **Supporting source:** None.
- **Implementation impact:** Affects Stage 2 only. A later merge is a migration, not a rewrite.
- **Status:** **Unresolved** (needs you).

## Q17 — Users, permissions and multi-entity
- **Type:** Business / Software
- **Original question:** Roles, and multi-entity from day one?
- **Research findings:** Not a legal question. The spec's tables all carry `entity`, which implies multi-entity. CARO GN states an electronic register must not be alterable without authorisation and must keep an audit trail.
- **Recommended decision:** Multi-entity from day one (`entity_id` on every table, enforced in queries). Roles: **preparer, reviewer, read-only**. Findings can be raised by the system and **acknowledged with a reason** by a reviewer, never deleted. Every change records who and when.
- **Supporting source:** [P-ICAI] CARO GN para 41 (register controls).
- **Implementation impact:** `user`, `role`, `entity_member`; audit columns on every table; append-only event stream.
- **Status:** **Proposed**.

## Q18 — Financial year, currency and rounding
- **Type:** Business / Accounting / Software
- **Original question:** Financial year, currency, rounding.
- **Research findings:** The Income-tax Act 2025 uses "tax year" (e.g. tax year 2026-27 from 1 April 2026) [S/P]. Book financial years were **not researched** (companies normally use 1 April – 31 March; exceptions are not established here). Rounding rules for depreciation under the Act or Schedule II were **not found**.
- **Recommended decision:** Entity setting `financial_year_start` (default 1 April), with the **tax year fixed to 1 April – 31 March**. Currency INR. Store paise (`NUMERIC(18,2)`), compute without intermediate rounding, round once at the line level using one documented rule (round half up to the paisa), display in rupees. Mark the rounding rule as a **CA-confirmable policy**.
- **Supporting source:** [P] section pages for tax year; software decision otherwise.
- **Implementation impact:** All engines take a `Decimal` context; one rounding function; tests lock it.
- **Status:** **Proposed**.

---

# Part 2 — New questions found during the research

These were not in Stage 0 and **change the design**. Please read N20, N22 and N23 in particular.

## N19 — "Wholly and exclusively" and partly used assets
- **Type:** Tax
- **Research findings:** 33(1) now says "used **wholly and exclusively**" for business (old 32(1) said "used for the purposes of the business"). 33(3)(b) limits the block deduction to a **fair proportionate part** where an asset is partly used for business (old section 38(2) equivalent). Whether the literal 2025 wording changes outcomes is **not established**.
- **Recommended decision:** Add a `business_use_pct` on the asset (default 100) and flag any asset under 100. Do not decide the proportion; record it with evidence. CA to confirm.
- **Supporting source:** [P-ICAI] ICAI reprint of the Act.
- **Implementation impact:** Affects what enters the block (additions at the business-use portion?) — **how** it enters the block is not established. Keep as a flag only in v1.
- **Status:** **Proposed**.

## N20 — Rule 25(2): the 40% cap for concessional-regime entities
- **Type:** Tax
- **Research findings:** Block depreciation cannot exceed **40% of the block WDV** for domestic companies opting under 199(3), 200(5) or 201(2), for individuals/HUFs/AOPs/BOIs under 202(1), and for co-operative societies under 203(5)/204(2). Not in the spec.
- **Recommended decision:** Add `entity.tax_regime` (`normal | concessional_<section>`) and apply the cap in the block engine. Whether additional depreciation is available under those regimes is **not established**; keep the entity-level switch and ask the CA.
- **Supporting source:** [P] https://www.incometaxindia.gov.in/w/rule-25-9 .
- **Implementation impact:** One more engine parameter and one more acceptance test.
- **Status:** **Proposed**.

## N21 — Block assignment depends on asset attributes and dates
- **Type:** Tax / Software
- **Research findings:** Some Appendix I lines depend on acquisition and put-to-use dates (e.g. motor cars 23 Aug 2019 – 31 Mar 2020 at 30%; on-hire vehicles at 30%/45%), on use (on hire or not) and on the type of equipment. Rule 25(7) allows lab-technology plant to be treated as part of a 40% block. Blocks are "same percentage" groups (section 2(17)).
- **Recommended decision:** Block assignment is a **rule evaluated from asset attributes**, with the rule version recorded on the block. Store a `tax_class_code` on the asset (chosen or suggested), not a rate.
- **Supporting source:** [P] Appendix I; [P-ICAI] section 2(17).
- **Implementation impact:** `asset.block` is derived/validated by rule, and a date change can move an asset between blocks — recomputation must handle this.
- **Status:** **Proposed**.

## N22 — Tax "actual cost" differs from book cost
- **Type:** Tax
- **Research findings:** Section 39: actual cost is **reduced** by GST input credit claimed, subsidies/grants/reimbursements, and costs met by others; **payments above ₹10,000 per day made otherwise than by a specified banking/online mode are excluded** (39(2)). Block additions use actual cost.
- **Recommended decision:** Each acquire/improve event carries a **tax cost adjustment** (amount + reason) next to the book amount. This stays on the **event**, not as a stored tax WDV on the asset, so acceptance test 1 still holds. Comparison with the old 43(1) cash rule was not done.
- **Supporting source:** [P-ICAI] ICAI reprint, section 39.
- **Implementation impact:** `asset_event.tax_adjustment`, `tax_adjustment_reason`. The block additions line sums tax cost, not book cost.
- **Status:** **Proposed**.

## N23 — Block WDV must never go negative; capital-gain trigger
- **Type:** Tax
- **Research findings:** See Q1: `C` in 41(1)(c) is capped at `(A − D) + B`.
- **Recommended decision:** Engine caps deductions and flags the excess.
- **Supporting source:** [P-ICAI] section 41(1)(c).
- **Implementation impact:** One extra engine rule and acceptance case beyond the spec's ten.
- **Status:** **Resolved** (pending action A1).

## N24 — Unabsorbed depreciation depends on profit (outside this module)
- **Type:** Tax
- **Research findings:** 33(11): the deduction is limited to available profits; any unabsorbed amount is carried forward indefinitely and treated as depreciation allowed (41(8)). That needs the entity's profit figure.
- **Recommended decision:** v1 computes **depreciation allowable before the profit cap** and exposes it to the tax computation module. Do not model carry-forward here.
- **Supporting source:** [P-ICAI] 33(11), 41(8).
- **Implementation impact:** Output field `allowable_before_profit_cap`. No carry-forward table.
- **Status:** **Resolved** (scope decision).

## N25 — Title-deed disclosure: two formats, not one
- **Type:** Legal / Regulatory
- **Research findings:** The CARO 3(i)(c) table has 6 columns (description, gross carrying value, held in name of, promoter/director/relative/employee, **period held**, reason, with "also indicate if in dispute"). The Schedule III table has 7 (adds **relevant balance-sheet line item**, uses **held since date**). CARO excludes properties where the company is a lessee under a duly executed lease.
- **Recommended decision:** Keep one `immovable` record carrying the **superset** of fields (line item, held-since date, in-dispute flag, lessee flag) and render both formats from it. This preserves the spec's "enter once" intent.
- **Supporting source:** [P-ICAI] CARO GN Appendix I; [S] Schedule III reproduction https://taxguru.in/?p=763587 (gazette G.S.R. 207(E), 24 Mar 2021, effective 1 Apr 2021, not read directly).
- **Implementation impact:** `immovable` gains `bs_line_item`, `in_dispute`, `is_lessee_property`.
- **Status:** **Proposed**.

## N26 — The CARO "proper records" test is more detailed than the spec
- **Type:** Legal / Regulatory
- **Research findings:** ICAI lists about 17 register items (description, classification, situation, quantity, original cost, year of purchase, date available for use, useful life, residual value, component breakup, revaluation adjustments, depreciation rate/basis, current and accumulated depreciation, impairment, sale/discard particulars). The register must reconcile to the books. Verification: annual may be reasonable; where impracticable, **at least once in every three years**; material discrepancies judged by cost, nature and criticality.
- **Recommended decision:** Drive the "assets lacking particulars" report from this list. Default verification cycle is an entity setting (suggest 12 months; 36 months as the maximum warning), not a hard-coded rule.
- **Supporting source:** [P-ICAI] ICAI GN paras 41, 43 — https://resource.cdn.icai.org/70956aasb56965.pdf .
- **Implementation impact:** Field-completeness checks; `verification_programme.cycle_months`.
- **Status:** **Proposed**.

## N27 — Schedule III CWIP ageing: what date starts the clock
- **Type:** Accounting / Regulatory
- **Research findings:** Schedule III requires ageing in four buckets (under 1 year, 1–2, 2–3, over 3 years) for projects in progress and temporarily suspended, a completion schedule for overdue or over-cost projects, and that totals tally with the balance sheet. The **start date for ageing** (first expenditure vs project start) was **not established** from the sources read.
- **Recommended decision:** Do not guess. Store both `started_on` and per-spend dates, and make the ageing basis a visible parameter until a CA confirms.
- **Supporting source:** [S] Schedule III reproduction (above); gazette not read.
- **Implementation impact:** Affects Stage 11 (CWIP) only.
- **Status:** **Proposed** — effectively **Unresolved** on the ageing start date; ask the CA.

## N28 — Spec says "AS 10"; Ind AS 16 / AS 10 text not verified
- **Type:** Accounting
- **Research findings:** The 2021 AS Rules list AS 1–5, 7, 9–29. AS 10's contents and the status of the older AS 6 were not verified. Schedule II Note 2 and Ind AS 16 were verified.
- **Recommended decision:** Refer in the product to "accounting standards applicable to the entity" and store the specific standard as data, until a CA confirms.
- **Supporting source:** [S] https://ca2013.com/rule/9-9-3-companies-accounting-standards-rules-2021-2/ .
- **Implementation impact:** Labels only.
- **Status:** **Proposed**.

---

# Actions needed from you (or a CA)

| # | Action | Why |
|---|---|---|
| A1 | Open the official "Income-tax Act 2025 as amended by FA 2026" PDF in a browser and confirm sections 33, 39, 41, 74, 75 and 2(17) match the text used here | Official site blocks my automated reads |
| A2 | Confirm G.S.R. 880(E) (1 Dec 2025) small-company limits, and the first year CARO uses them | Secondary sources only |
| A3 | Confirm Rule 25 and Appendix I against gazette G.S.R. 198(E), and check for later amendments | Seeded rates drive every calculation |
| A4 | Supply the industry-specific Schedule II plant lives you need (or confirm none are needed for v1) | Garbled in extraction |
| A5 | Decide: extend the event list with `opening` (Q14) | Small spec change |
| A6 | Provide the Financial Spine contract and stack (Q15) and say whether I may read the Compliance Calendar project (Q16) | Cannot be researched |
| A7 | CA to answer: Part C lives for Ind AS companies (Q7); ships/aircraft in 33(8)(d) (Q5); additional depreciation under concessional regimes (N20); partly-used assets (N19); CWIP ageing start (N27); opening vs closing base for the 10% test (Q11); ROU in the deferred tax bridge (Q13) | Judgement calls |

# Source index

| Source | Tag | Link |
|---|---|---|
| Income-tax Act 2025 with 1961 mapping (ICAI) | P-ICAI | https://caalley.com/icaipub/dt/88381dtc-aps2500.pdf |
| Section 33 pages | P | https://www.incometaxindia.gov.in/w/section-33-180 ; https://www.incometaxindia.gov.in/w/section-33-187 |
| Rule 25, Income-tax Rules 2026 | P | https://www.incometaxindia.gov.in/w/rule-25-9 |
| Appendix I, Income-tax Rules 2026 | P | https://www.incometaxindia.gov.in/w/appendix-i-1 |
| Notification 22/2026 (G.S.R. 198(E)) | P | https://www.incometaxindia.gov.in/w/notification-no.-22/2026-f.-no.-370142/41/2025-tpl-/-g.s.r.-198-e- |
| Finance Bill 2026 gazette text | P | https://egazette.gov.in/WriteReadData/2026/269757.pdf |
| ICAI Guidance Note on Schedule II | P-ICAI | https://resource.cdn.icai.org/41241research31047.pdf |
| ICAI EAC opinion, Vol. 37 Query 12 | P-ICAI | https://eacopinion.icai.org/html/37/12.pdf |
| ICAI Guidance Note on CARO 2020 (Revised 2022) | P-ICAI | https://resource.cdn.icai.org/70956aasb56965.pdf |
| Ind AS Rules 2015, Rule 4 | S | https://ca2013.com/rule/rule-4-companies-indian-accounting-standards-rules-2015-2/ |
| AS Rules 2021 | S | https://ca2013.com/rule/9-9-3-companies-accounting-standards-rules-2021-2/ |
| Ind AS 16 / 38 / 116 | S | https://ca2013.com/indian-accounting-standard-ind-16/ ; https://ca2013.com/indian-accounting-standard-ind-38/ ; https://ca2013.com/?p=34586 |
| Small-company thresholds (G.S.R. 880(E)) | S | https://www.scconline.com/blog/post/2025/12/02/mca-notified-expansion-threshold-limit-small-companies-2025-compliance-update-scctimes/ |
| Schedule III amendment (G.S.R. 207(E)) | S | https://taxguru.in/?p=763587 |
