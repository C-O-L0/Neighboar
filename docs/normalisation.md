# Normalisation

This document checks that the 13 PostgreSQL tables (`db/postgres/001_schema.sql`, `006_households.sql`; types refined by `007_domains.sql`) are in Boyce-Codd normal form, using the method of Lec04 p.9-28: write down the functional dependencies (FDs) that the business rules make true, find each table's candidate keys with attribute closure, and check that the left side of every non-trivial FD is a superkey.

## Method

- **FD.** X → Y holds in a table when any two rows that agree on X must agree on Y (Lec04 p.9). It is a statement about every legal instance, so it comes from the business rules, not from the data. A data instance can show that an FD fails; it cannot prove that one holds (Lec04 p.11). Each FD below names the rule it rests on.
- **Closure.** X⁺ is every attribute that X determines under Armstrong's axioms (reflexivity, augmentation, transitivity; Lec04 p.9-20). X is a superkey when X⁺ is the whole table, and a candidate key when no proper subset of X is a superkey.
- **BCNF.** A table is in BCNF when, for every non-trivial FD X → Y that holds in it, X is a superkey (Lec04 p.21-28). BCNF implies 3NF.
- Only FDs with a single attribute on the right are listed. The others follow by the union rule. Trivial FDs (Y ⊆ X) are left out.

## Tables

### town (town_id, code, name)

Rules: each town has one id, one HDB property-dataset code and one resale-dataset name, and no two towns share any of them (`UNIQUE` on `code` and `name`).

| FD | Rule |
| --- | --- |
| town_id → code, name | one row per town |
| code → town_id, name | a code names one town |
| name → town_id, code | a name names one town |

Candidate keys: {town_id}, {code}, {name}. Every left side is a candidate key, so **BCNF**.

### flat_type (flat_type_id, name, is_resale_type)

| FD | Rule |
| --- | --- |
| flat_type_id → name, is_resale_type | one row per flat type |
| name → flat_type_id, is_resale_type | names are unique |

Candidate keys: {flat_type_id}, {name}. **BCNF**.

### flat_model (flat_model_id, name)

| FD | Rule |
| --- | --- |
| flat_model_id → name | one row per model |
| name → flat_model_id | names are unique |

Candidate keys: {flat_model_id}, {name}. **BCNF**.

### building (building_id, town_id, block, street, year_completed, lease_commence_year, max_floor, residential, commercial, market_hawker, miscellaneous, multistorey_carpark, precinct_pavilion, in_property_dataset, latitude, longitude)

Rules: HDB identifies a block by its block number and street. A block is in one town, was completed in one year, has one lease that began in one year, one top floor, one set of use flags, one location and one source.

| FD | Rule |
| --- | --- |
| building_id → every other attribute | the surrogate key: one row per block |
| block, street → building_id | a block number and street name one block (`building_block_street_key`) |

**Closure of {block, street}.** Start with X⁺ = {block, street}.

1. block, street → building_id (rule above), so X⁺ = {block, street, building_id}.
2. building_id → town_id, year_completed, lease_commence_year, max_floor, residential, commercial, market_hawker, miscellaneous, multistorey_carpark, precinct_pavilion, in_property_dataset, latitude, longitude (transitivity), so X⁺ now holds all 16 attributes.

{block, street}⁺ is the whole table, so {block, street} is a superkey. Neither {block}⁺ = {block} nor {street}⁺ = {street} is the whole table: many streets have a block 1, and a street has many blocks. So {block, street} is a **candidate key**, beside the primary key {building_id}.

Possible FDs that do not hold, and why:

- street → town_id: not a rule the sources state. HDB gives the town for each block, not each street, and a road can run through more than one town. In this snapshot no street happens to have blocks in two towns (all 657 streets checked), but an instance cannot prove an FD (Lec04 p.11). This is the one assumption the BCNF claim rests on: if the team took street → town_id as a rule, town_id would have to move to a street table.
- latitude, longitude → building_id: no two located blocks share coordinates today, but coordinates are a geocoding result, not an identifier, and 2,561 blocks have none (NULL), so they cannot be a key.
- year_completed → lease_commence_year: the lease often starts in a different year from completion; 8,403 blocks have the two years different, so no FD in either direction.

Every non-trivial FD has a candidate key on the left. **BCNF**.

### building_flat_supply (building_id, flat_type_id, sold_units, rental_units)

| FD | Rule |
| --- | --- |
| building_id, flat_type_id → sold_units, rental_units | one count per block and flat type |

Candidate key: {building_id, flat_type_id}. No part of the key determines a count on its own: a block has different counts per type, and a type has different counts per block. **BCNF**. This table is also the 1NF repair of the property file's wide columns (one pair of columns per flat type) into rows.

### resale_transaction (txn_id, building_id, flat_type_id, flat_model_id, txn_month, storey_min, storey_max, floor_area_sqm, remaining_lease_months, resale_price, source)

Rules: each sale gets its own id. The source has no unit number, and 318 rows are identical in every column yet are separate sales (Lec03 p.6: a table is a multiset), so no combination of the other columns identifies a sale.

| FD | Rule |
| --- | --- |
| txn_id → every other attribute | one row per sale |

Candidate key: {txn_id} only (the 318 identical rows rule out any key built from the other columns).

Possible FDs that do not hold, and why:

- building_id, txn_month → remaining_lease_months: looks derivable from the block's lease start year, but HDB's own figures drift by up to 18 months for sales in the same block and month (`docs/data_dictionary.md`), so it is recorded per sale.
- building_id, flat_type_id → floor_area_sqm or flat_model_id: one block holds flats of the same type with different areas and models.
- building_id → lease_commence_year would hold, which is why that attribute is not in this table (next section).

**BCNF**.

#### The update anomaly that moving lease_commence_year to building removed

The resale file repeats `lease_commence_date` on every sale. Kept on `resale_transaction`, the table would have the FD **building_id → lease_commence_year** with building_id not a superkey of the sales table: a BCNF violation, and a redundancy (Lec04 p.4-6).

- **Update anomaly.** A block's lease start year would be stored once per sale, so as many times as the block has sales. Correcting it means updating every one of those rows; missing one leaves the block with two lease years. The snapshot already has exactly that: 37 TEBAN GDNS RD has 11 sales saying 1966 and 1 saying 1981.
- **Insertion anomaly.** A block with no sales could not record its lease year.
- **Deletion anomaly.** Deleting a block's last sale would lose its lease year.

Decomposing on the FD (Lec04 p.7, p.26-35) moves `lease_commence_year` to `building`, where building_id is the key. The split is lossless: the common attribute building_id is a key of `building`, so joining the two tables gives back exactly the original rows. It is also dependency-preserving, since the FD now sits inside one table. The Teban conflict was settled once, while cleaning, by the year that fits the sales' own remaining leases (1966), and it cannot recur.

### buyer (buyer_id, email, password_hash, display_name, is_admin, created_at, last_active_at)

| FD | Rule |
| --- | --- |
| buyer_id → every other attribute | one row per account |
| lower(email) → buyer_id | one account per email address, ignoring case (`buyer_email_lower_key`) |

Candidate keys: {buyer_id} and the email (unique ignoring case). **BCNF**.

### saved_building (buyer_id, building_id, note, saved_at)

| FD | Rule |
| --- | --- |
| buyer_id, building_id → note, saved_at | a buyer saves a block once, with one note |

Candidate key: {buyer_id, building_id}. Note and time depend on the pair, not on either part (Lec01 p.24's "grade on Enrolls"). **BCNF**.

### hawker_centre (hawker_id, name, address, postal_code, status, stall_count, latitude, longitude)

| FD | Rule |
| --- | --- |
| hawker_id → every other attribute | one row per centre (NEA's id) |

Candidate key: {hawker_id} only.

Possible FDs that do not hold as rules:

- postal_code → name, address, ...: in this snapshot all 129 postal codes happen to differ, but that does not make it an FD (Lec04 p.11). In Singapore a postal code identifies a building, and two centres can share one building or one postcode, so it is not a business rule and no UNIQUE constraint is declared.
- name → hawker_id: names are unique in this snapshot, but nothing in NEA's data makes them so, and centres are renamed.
- address → ...: only 112 distinct addresses for 129 centres; several centres share an address.

The only FDs have hawker_id on the left. **BCNF**.

### household (household_id, created_at)

| FD | Rule |
| --- | --- |
| household_id → created_at | one row per household |

**BCNF**.

### household_member (buyer_id, household_id, seat, joined_at)

| FD | Rule |
| --- | --- |
| buyer_id → household_id, seat, joined_at | an account is in at most one household (the primary key) |
| household_id, seat → buyer_id | one buyer per seat of a household (`UNIQUE (household_id, seat)`) |

Candidate keys: {buyer_id} and {household_id, seat}. ({household_id, seat}⁺ = {household_id, seat, buyer_id, joined_at}, the whole table.) Both left sides are candidate keys. **BCNF**.

### household_invitation (inviter_id, invitee_id, created_at)

| FD | Rule |
| --- | --- |
| inviter_id → invitee_id, created_at | one outstanding invitation per inviter |

Candidate key: {inviter_id}. invitee_id → inviter_id does not hold: a buyer can have invitations from several people. **BCNF**.

### household_saved (household_id, building_id, note, note_by, saved_by, saved_at)

| FD | Rule |
| --- | --- |
| household_id, building_id → note, note_by, saved_by, saved_at | a household saves a block once |

Candidate key: {household_id, building_id}. note_by and saved_by depend on the pair: either member can save or annotate any block. **BCNF**.

## Result

Every table is in BCNF: in each, the left side of every non-trivial functional dependency is a candidate key. The schema is described as BCNF in README.md, docs/diagrams/erd.dot and the header of `db/postgres/007_domains.sql`. (`001_schema.sql` still says "3NF, nine tables" in its first line; it is an applied migration, and editing it would change its checksum, so the correction is recorded here and in 007 instead.)

The MongoDB model is deliberately not normalised: `resale_transactions` copies town, block, street and lease year, and `building_profiles` embeds statistics and recent sales, trading redundancy for one-read pages (Lec04 p.36, "efficiency vs redundancy"). Those copies are kept consistent by the ETL and by the admin transactions that recompute them.
