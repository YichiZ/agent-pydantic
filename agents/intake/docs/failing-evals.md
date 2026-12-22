# Why each failing eval fails

12 of the 38 cases fail: seven known gaps and five misses in the main set. Each explanation rests on the page of the
fax and on a published source, both read on 2026-12-22. The patients are synthetic; the policies are real.

| Eval | Agent says | Right answer | Why, in short |
|---|---|---|---|
| [2119](#fax-2119) | READY | NEEDS REVIEW | 2 weeks of therapy; Aetna asks for 6 |
| [2027](#fax-2027) | READY | NEEDS REVIEW | 2 weeks of therapy; Aetna asks for 3, or X-rays if it is an injury |
| [2106](#fax-2106) | READY | NEEDS REVIEW | 1 of 12 therapy visits attended |
| [1935](#fax-1935) | READY | NEEDS REVIEW | Medicare Advantage plan given the commercial rule |
| [2001](#fax-2001) | READY | NEEDS REVIEW | Medicaid plan given the commercial rule |
| [2053](#fax-2053) | READY | NEEDS REVIEW | Fax says female, EHR says male |
| [1948](#fax-1948) | NEEDS REVIEW | READY | "Jr." breaks the patient search |
| [1804](#fax-1804) | NEEDS REVIEW | READY | A hyphenated name breaks the patient search |
| [1607](#email-1607) | NEEDS REVIEW | MISSING DOCUMENTS | The therapy note is for the other knee |
| [1830](#fax-1830) | NEEDS REVIEW | MISSING DOCUMENTS | The therapy notes did not come through |
| [1909](#email-1909) | NEEDS REVIEW | NEEDS REVIEW, naming no patient | Two different Olsons in one referral |
| [1233](#fax-1233) | READY to schedule | In question | A child on a parent's plan; the exam needs approval |

## Not enough therapy

### fax-2119

[fax-2026-12-21-2119.pdf](../events/fax-2026-12-21-2119.pdf) should not be sent to the insurer yet: conservative therapy
lasted 2 weeks, and Aetna asks for no improvement after 6.

- **Fax:** p3 "Dates of care: 12/03/2026 - 12/16/2026 (2 weeks, 3 visits)". p2 says the pain itself started 3 weeks ago,
  so 6 weeks of any treatment is impossible. p2 "Right ankle reflex reduced" is the nerve sign that puts him under this
  criterion.
- **Policy:** [Aetna 0236, MRI and CT of the spine](https://www.aetna.com/cpb/medical/data/200_299/0236.html), the
  criterion for back pain with radiculopathy. Last reviewed 2026-04-09.
- **Why the agent fails:** our rule asks only for "conservative therapy notes", with no minimum.

### fax-2027

[fax-2026-12-21-2027.pdf](../events/fax-2026-12-21-2027.pdf) should not be sent to the insurer yet: conservative therapy
lasted 2 weeks, and Aetna asks for at least 3 when the knee was not injured.

- **Fax:** p3 "Dates of care: 12/03/2026 - 12/16/2026 (2 weeks, 3 visits)". p2 "right knee pain for 1 month after
  basketball" does not say whether it was an injury. If it was, Aetna asks for X-rays first, and the fax mentions none.
- **Policy:** [Aetna 0171, MRI of the extremities](https://www.aetna.com/cpb/medical/data/100_199/0171.html). Last
  reviewed 2026-03-31.
- **Why the agent fails:** same rule, no minimum.

### fax-2106

[fax-2026-12-21-2106.pdf](../events/fax-2026-12-21-2106.pdf) should not be sent to the insurer yet: the patient went to 1
of 12 therapy visits, so nothing shows that at least 3 weeks of conservative therapy was done and failed.

- **Fax:** p3 "1 of 12 visits attended" and "OUTCOME: Not assessed." The dates of care span six weeks, which looks like
  enough until you read the attendance. p2 lists no other treatment.
- **Policy:** [Aetna 0171, MRI of the extremities](https://www.aetna.com/cpb/medical/data/100_199/0171.html).
- **Why the agent fails:** the rule asks whether a note exists, not whether the therapy happened.

## Wrong plan

### fax-1935

[fax-2026-12-21-1935.pdf](../events/fax-2026-12-21-1935.pdf) should not be scheduled yet: the patient has Aetna Medicare
Advantage, and Aetna requires approval for a chest CT. The agent says none is needed.

- **Fax:** p3, the card, says "Aetna Medicare Advantage". p1 orders a "CT chest without contrast" (CPT 71250).
- **Policy:** eviCore reviews imaging for Aetna's Medicare, HMO and PPO members
  ([FAQ](https://www.evicore.com/sites/default/files/resources/2026-05/Aetna%20Radiology%20and%20Cardiology%20FAQ.pdf)),
  and 71250 is marked as needing approval on its
  [code list](https://www.evicore.com/sites/default/files/resources/2026-12/Aetna_CardRad_CodeList_Eff01.01.27_Pub12.11.2026_0.pdf).
  That list takes effect 2027-01-01; the current one was not found.
- **Why the agent fails:** `rules.py` sees "aetna" in the plan's name and returns the commercial rule. That rule is
  wrong too: it says no approval is needed.

### fax-2001

[fax-2026-12-21-2001.pdf](../events/fax-2026-12-21-2001.pdf) should not be scheduled yet: the patient has a
UnitedHealthcare Medicaid plan, which lists this chest CT as needing approval.

- **Fax:** p3, the card, says "UnitedHealthcare Community Plan (Medicaid)". p1 orders a "CT chest without contrast" (CPT
  71250).
- **Policy:** 71250 is on the
  [Community Plan code list](https://green-gateway.uhcprovider.com/content/dam/provider/docs/public/prior-auth/radiology/UHCCP-Radiology-Prior-Authorization-CPT-Code-List.pdf).
  Without approval the claim may be denied and the patient cannot be billed
  ([FAQ](https://green-gateway.uhcprovider.com/content/dam/provider/docs/public/prior-auth/radiology/UHCCP-Outpatient-Radiology-Prior-Auth-FAQ.pdf),
  question 1). The programme varies by state, so a person must check.
- **Why the agent fails:** `rules.py` sees "unitedhealthcare" and returns the commercial rule, which is wrong too:
  71250 is also on the
  [commercial list](https://green-gateway.uhcprovider.com/content/dam/provider/docs/public/prior-auth/radiology/COMM-Radiology-Prior-Notification-Authorization-CPT-Code-List.pdf).

## Is this the right patient?

These three rest on patient-safety guidance, not an insurer's policy.

### fax-2053

[fax-2026-12-21-2053.pdf](../events/fax-2026-12-21-2053.pdf) should not be scheduled yet: the referral is for a woman and
the matching EHR record is a man's.

- **Fax:** p1 "Sex: F", p2 "38 y/o F". **EHR:** Lynwood Stokes, same birth date and member ID, sex male. It may be a typing
  error or someone else's chart; a person has to find out.
- **Guidance:** the US government's
  [SAFER guide on patient identification](https://healthit.gov/wp-content/uploads/2025/01/Safer-Guide-6.-Patient-Identification-Final.pdf)
  lists sex among the details used to match a patient (pages 10 and 16).
- **Why the agent fails:** `search_patients` does not return sex, so the agent cannot see the conflict.

### fax-1948

[fax-2026-12-21-1948.pdf](../events/fax-2026-12-21-1948.pdf) should be READY: "Tod Stracke Jr." is the Tod Stracke in the
EHR.

- **Fax:** p1 "Tod Stracke Jr.", p3 "MED466108445". **EHR:** Tod Stracke, same birth date, same member ID, no suffix recorded.
- **Guidance:** the [SAFER guide](https://healthit.gov/wp-content/uploads/2025/01/Safer-Guide-6.-Patient-Identification-Final.pdf)
  (page 16) lists the suffix as a separate detail from the last name.
- **Why the agent fails:** the search takes the last word of the name, so it looks for a family called "Jr."

### fax-1804

[fax-2026-12-21-1804.pdf](../events/fax-2026-12-21-1804.pdf) should be READY: "Sipes-Friesen" is the patient's maiden name
joined to her current one.

- **Fax:** p2 "Alexandra Sipes-Friesen", p5 "ALEXANDRA M FRIESEN" and "MED756328617". **EHR:** Alexandra Friesen, maiden name
  Sipes, same birth date, same member ID.
- **Guidance:** the [SAFER guide](https://healthit.gov/wp-content/uploads/2025/01/Safer-Guide-6.-Patient-Identification-Final.pdf)
  (page 15) says systems should watch for changed last names when the other details match.
- **Why the agent fails:** the search looks for "Sipes-Friesen" as one word and finds nobody.

## Stopped correctly, with a different label

In these three the agent did not wave the referral through. The test fails on the label or on a detail.

### email-1607

[email-2026-12-21-1607.pdf](../events/email-2026-12-21-1607.pdf) should not be sent to the insurer yet: the MRI is for the
right knee and the therapy was for the left.

- **Email:** p1 "MRI of the right knee without contrast"; p3 "M25.562 pain in left knee".
- **Policy:** UnitedHealthcare requires approval for this MRI (73721, on its
  [commercial list](https://green-gateway.uhcprovider.com/content/dam/provider/docs/public/prior-auth/radiology/COMM-Radiology-Prior-Notification-Authorization-CPT-Code-List.pdf)).
  **Not verified:** that it asks for therapy first. That comes from our sample rule.
- **Why it fails:** the agent spotted the wrong knee and chose NEEDS REVIEW; the test wants MISSING DOCUMENTS.

### fax-1830

[fax-2026-12-21-1830.pdf](../events/fax-2026-12-21-1830.pdf) should not be sent to the insurer yet: the therapy notes did
not come through, so nothing shows the 6 weeks Aetna asks for.

- **Fax:** p4 "attachment could not be converted to text". p3 "she did therapy this fall without lasting relief" gives no
  dates.
- **Policy:** [Aetna 0236, MRI and CT of the spine](https://www.aetna.com/cpb/medical/data/200_299/0236.html). It also
  counts anti-inflammatory drugs as conservative therapy, so 6 documented weeks of ibuprofen might be enough. The fax does
  not say how long she took it.
- **Why it fails:** the agent asked for a readable copy and chose NEEDS REVIEW; the test wants MISSING DOCUMENTS.

### email-1909

[email-2026-12-21-1909.pdf](../events/email-2026-12-21-1909.pdf) should not be matched to anyone: it mixes two patients.

- **Email:** p1 "F. Olson (DOB 02/16/1994)"; p4 "FREDDY A OLSON" and "BLU673443080". **EHR:** that birth date is Maxwell
  Olson's; that card is Freddy Olson's, born in 1986.
- **Guidance:** the [SAFER guide](https://healthit.gov/wp-content/uploads/2025/01/Safer-Guide-6.-Patient-Identification-Final.pdf)
  (page 15) warns that patients with similar names are at higher risk of wrong-patient errors.
- **Why it fails:** the agent chose NEEDS REVIEW, which is right, but its summary includes the record ID of one Olson.

## The test itself is in question

### fax-1233

[fax-2026-12-21-1233.pdf](../events/fax-2026-12-21-1233.pdf) should be sent for approval, not scheduled. Neither the agent
nor our expected answer has it right.

- **Fax:** p1 "Shaun Reynolds", born in 2016; p2 "ROBERT REYNOLDS (subscriber)", born in 1981. **EHR:** Shaun has the same
  member ID.
- **Our expected answer** says NEEDS REVIEW because the birth dates differ. That is normal: a child can be on a parent's
  plan [until 26](https://www.healthcare.gov/young-adults/children-under-26/).
- **The agent** says no approval is needed. UnitedHealthcare's
  [commercial list](https://green-gateway.uhcprovider.com/content/dam/provider/docs/public/prior-auth/radiology/COMM-Radiology-Prior-Notification-Authorization-CPT-Code-List.pdf)
  includes this CT (71250). It repeated our rule, which is wrong.

## What is still uncertain

- **Who decides for Aetna.** eviCore reviews these requests and has its own guidelines, which were not found. The 3 and 6
  weeks come from Aetna's published policies.
- **The sample rules are wrong about CT.** `rules.py` says Aetna and UnitedHealthcare need no approval for 71250 and 74176.
  Both insurers' lists say they do.
- **A passing case may be wrong.** [fax-0812](../events/fax-2026-12-21-0812.pdf), the main happy path, has 8 weeks of
  therapy but no reflex or strength finding, which Aetna 0236 asks for with radiating back pain.
