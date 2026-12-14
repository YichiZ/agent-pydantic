"""Extract a claim's fields from one Cleanlab claim text with Terra on Codex.

uv run python agents/fnol/app.py        # row 0 of the CSV
uv run python agents/fnol/app.py 7      # row 7
"""

import csv
from enum import StrEnum, auto
import sys
from pathlib import Path

from pydantic import BaseModel
from pydantic_ai import Agent

CSV = Path(__file__).parent / "evals/.datasets/emails_fnol.csv"

SYSTEM_PROMPT = """
You extract the fields of an insurance claim from the text of a claimant. Leae a field null when the text does not give it.

Write dates as YYYY-MM-DD and amounts as whole dollars.

For policy number is POL followed by numbers.

For names, use the full name if possible.

The channel cannot be null.
"""


class Header(BaseModel):
    claim_id: str | None
    report_date: str | None
    incident_date: str | None
    reported_by: str | None
    channel: str | None  # Email, Phone, In-Person or Portal


class PolicyDetails(BaseModel):
    policy_number: str | None
    policyholder_name: str | None
    coverage_type: str | None  # Property, Auto or Liability
    effective_date: str | None
    expiration_date: str | None


class InsuredObject(BaseModel):
    object_id: str | None
    object_type: str | None  # Building or Vehicle
    make_model: str | None
    year: int | None
    location_address: str | None
    estimated_value: int | None


class IncidentDescription(BaseModel):
    incident_type: (
        str | None
    )  # e.g. rear_end_collision, burst_pipe_flood, slip_and_fall
    location_type: str | None  # e.g. residence_interior, parking_lot, intersection
    estimated_damage_amount: int | None
    police_report_number: str | None

# This is the Structured Output that matches the ground-truth
class Claim(BaseModel):
    header: Header
    policy_details: PolicyDetails | None
    insured_objects: list[InsuredObject] | None
    incident_description: IncidentDescription


class ObjectType(StrEnum):
    BUILDING = auto()
    VEHICLE = auto()

class ChannelType(StrEnum):
    PHONE = auto()
    IN_PERSON = auto()
    EMAIL = auto()
    PORTAL = auto()

class LocationType(StrEnum):
    COMMERCIAL_PROPERTY = auto()
    RESIDENCE_INTERIOR = auto()
    RESIDENCE_EXTERIOR = auto()
    PARKING_LOT = auto()
    INTERSECTION = auto()
    RESIDENTIAL_STREET = auto()
    HIGHWAY = auto()


class InsuredObject(BaseModel):
    id: str | None | None
    type: ObjectType | None
    address: str | None
    make_model: str | None
    year: str | None
    value: str | None

# This is constructured manually, by looking at the csv. 
class ProductSchema(BaseModel):
    channel: ChannelType
    report_date: str | None
    incident_date: str | None
    incident_description: str | None
    incident_location: LocationType | None  # Where the accident happened.
    owner_name: str | None
    claim_id: str | None
    policy_id: str | None
    insured_objects: list[InsuredObject] | None
    policy_start_date: str | None
    policy_end_date: str | None
    police_report_number: str | None
    police_report_description: str | None
    damage_estimate: str | None
    references: str | None
    media_items: str | None
    additional_notes: str | None


agent = Agent(
    "openai-codex:gpt-6.1-terra", output_type=ProductSchema, system_prompt=SYSTEM_PROMPT
)

INPUT_PROMPT = """
[Email received: 2024-04-22]

Subject: Property claim from Jennifer Garcia—CLM-424063 (Shopping Center Incident)

Hi—this is Jennifer Garcia, and I’m writing because, honestly, I’m still kind of in shock about what happened this morning. They gave me this claim reference CLM-424063 when I called the help line earlier, but I figured I should also email so everything’s in writing—it’s just been a really stressful day, and I want to make sure nothing gets missed. Not sure how these things usually work, I guess you’ll get back to me? Anyway...

I’m the owner on Policy POL-787532354, with property coverage for my home at 6650 Broadway in Georgetown (you probably have it already under the id 656048, it’s the single-family one built in ‘72—big front yard, needs new gutters, but that’s not the issue today). My policy’s only been active since December 20th of last year, I think it's valid through all of June. My daughter had a doctor’s appointment at the clinic near the shopping center, so I parked in the lot there at around 8:30 AM and ran inside. When we came back, there were these broken flowerpots and spray paint all over part of our fence panels—they’d actually hauled stuff from some landscaping shop or something and smashed it on our property. I don’t even know who’d do that. It looked intentional, not like an accident, and my neighbor Sandra saw two teenagers running off but couldn’t see any faces.

I called the police right away and got the report number (PR-20250822-4864, if that helps). The officer said it counted as property damage, and they made a note of everything. So here’s everything, I hope.

Nothing’s really happened like this before, so I’m not sure what to expect, but honestly it looks like around $5,800 worth of repairs—$5,834 is what the contractor estimated, anyway, though my husband keeps thinking it’ll cost more with labor. The main thing is the cosmetic repairs, but now I’m worried about the wood swelling if it rains this week. It’s just so frustrating because we only painted that fence last year! Oh, and I hope this email is okay for the claim—I never know if I should call again. I did get an email confirmation back when I called in too.

Let me know if you need more info or pictures (I’ve got like 40 on my phone, some are blurry because my dog was running around but you can see most of the damage). Sorry this message is long—I’m still kind of frazzled and my coffee spilled all over my planner this
"""

INPUT_PROMPT2 = """
"[In-person report timestamp: 2025-08-22]

Michael Miller was greeted by Joanne in the lobby to report an incident. For following up with the report in the future, the claim was assigned under —CLM-748422—.

The incident itself happened just yesterday when they received a phone call. It was the store manager, and she sounded pretty freaked out. I guess someone broke in the night before and, well, deliberately trashed part of the place. Their townhouse building at 2850 Main St. in Lexington (it’s the business location too) got hit. They do have a policy on it—POL-930881789, which he took out last year, on March 3rd, and it’s supposed to still be good till March 2nd, 2026, covering said townhouse (PROP-199807).

Upon arrival, Michael saw broken windows, some of the shelving units got knocked down, and they spray-painted the back wall with a bunch of nonsense. He’s told the damage comes to almost ten grand—a little less, actually, $9415 the repair guys estimated. The police showed up yesterday, took a report themselves. He hasn’t had anything like this in the decade the building’s been up (it was built in 2014)."
"""

INPUT_PROMPT3 = """
"[Portal submission timestamp: 2025-08-30]

Submitted by Jennifer Johnson
Claim ID: CLM-988147
Policy Number: POL-467268181

Incident Details:
Date: August 30, 2025
Location: Shopping center parking lot, Highland Avenue
Time: Approximately 12:30 PM

Description:
I was driving my 2019 Mercedes GLC (VIN: VIN19157663903019200) when another vehicle struck the driver's side in a T-bone collision. The impact occurred as I was navigating through the parking lot near the intersection by the new coffee shop.

Vehicles on Policy:
1. 2017 BMW X3 (VIN: VIN95384130612982136) - estimated value $15,265 (not involved in incident)
2. 2019 Mercedes GLC (VIN: VIN19157663903019200) - estimated value $20,372 (damaged vehicle)

Policy Information:
Coverage Type: Auto
Effective Date: November 19, 2023
Expiration Date: May 31, 2025

Damage Assessment:
Estimated repair cost: $22,631
Damage includes: Significant side panel damage, inoperable doors, bent front wheel, broken windows
Vehicle required towing due to unsafe driving condition

Police Report:
Officer responded to scene
Report Number: PR-20250830-7127
Official report pending due to department backlog

Additional Notes:
Submitted same day as incident. Photos and documentation uploaded to portal. Available for follow-up as needed."
"""

out_dir = Path(__file__).parent / "outputs"
out_dir.mkdir(exist_ok=True)
out_path = out_dir / "claims.jsonl"
out_path2 = out_dir / "claims2.jsonl"
out_path3 = out_dir / "claims3.jsonl"

import asyncio

async def extract_all(texts) -> list[str]:
    async def one(text) -> str:
        result = await agent.run(text)
        return result.output.model_dump_json()

    return await asyncio.gather(*(one(t) for t in texts))


if __name__ == "__main__":
    row = int(sys.argv[1]) if len(sys.argv) > 1 else None
    with CSV.open(encoding="utf-8") as f:
        texts = [r["claim_text"] for r in csv.DictReader(f)]

        # Run three times.
        with out_path.open("w", encoding="utf-8") as out:
            lines = asyncio.run(extract_all(texts[:row]))
            out.write("\n".join(lines) + "\n")

        with out_path2.open("w", encoding="utf-8") as out:
            lines = asyncio.run(extract_all(texts[:row]))
            out.write("\n".join(lines) + "\n")

        with out_path3.open("w", encoding="utf-8") as out:
            lines = asyncio.run(extract_all(texts[:row]))
            out.write("\n".join(lines) + "\n")

