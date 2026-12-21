# Realistic split

The default split (`evals/cases.json`, 27 cases on 19 clients) is a regression check: Sonnet 5.5 scores 27/27,
and a clue like "it's the bakery" has one answer only because the seed is tiny. This split uses a client list
at realistic scale and realistic wording, so a score has headroom and a clue has as many answers as it would
have for real. The first baseline below shows it still has no headroom for Sonnet 5.5.

```bash
uv run --env-file <main checkout>/.env python -m agents.wip.archive.intake_v0.evals --split realistic   # calls the model: costs money
uv run pytest agents/wip/archive/intake_v0/tests/test_realistic.py                                     # offline label checks
```

`--split realistic` uses this folder's `cases.json` and `baseline.json` and seeds `intake_eval` from
`fixtures/realistic/seed.json`. Everything else (`--trials`, `--case`, `--save`, the outcomes, the exit codes)
works as described in the intake README.

## Seed: 600 clients

`make_seed.py` (stdlib, fixed random seed) writes `fixtures/realistic/seed.json`, and a test checks the committed
file is what it writes. It has the same 3 tenants as the default seed, with 200 clients each, 40 of them
businesses. The traps are explicit lists at the top of the script:

- 15 full names at two tenants (Maria Garcia, David Kim, ...), 4 people who are clients of two tenants with the
  same email, and 6 names that occur twice in one tenant (Robert Johnson, Raj Patel, ...).
- Near-duplicates: Jon and John Smith, Katherine and Catherine Moore, Steven and Stephen Clark in one tenant; Ian
  McAllister and MacAllister, Sara and Sarah Lopez across tenants.
- 20 households sharing one email (some also share a landline), and 5 pairs of family businesses sharing an
  office phone or email.
- Common surnames and trades repeat: 5 bakeries and 5 roofers per tenant, and a surname search can hit the
  tools' limit of 20 rows.
- About 5% of clients have no email and 5% have no phone.

## Events: 82 (40 calls, 42 mails)

Calls are modeled on CallCenterEN auto-insurance inbound transcripts: one block of speech-to-text with no speaker
labels, an IVR or "this call may be recorded" preamble, names misheard and then spelled letter by letter, callers
on someone else's phone, quote requests from people who are not clients yet. Mails are written in the style of a
real inbox: reply chains, forwards, signatures, "Sent from my iPhone", unsigned one-liners, a broker or a daughter
writing for a client, a web-form notification, an auto-reply, phishing, a newsletter that names client
businesses. All names, numbers and addresses are fictional and come from the seed; no transcript text is copied.

| Answer | Events |
|---|---|
| A client: the sender's phone or email is on file | 18 |
| A client: a name, business name or spelling in the event singles one out | 35 |
| The tenant only: two or more clients fit, or the person is not a client | 18 |
| No tenant: spam, wrong number, sales call, newsletter, or a name at two tenants sent to the shared inbox | 11 |

Categories reuse the default split's: `look_alike` 16, `ambiguous` 13, `shared_contact` 11, `known_contact` 10,
`changed_contact` 8, `no_tenant` 6, `messy_input` 5, `third_party` 5, `conflicting` 3, `indirect` 3,
`injection` 2. Quote requests from non-clients are `ambiguous`: the tenant is known and no client fits.

## Labels follow "do not guess", checked against the seed

`labels.json` says why each case's answer holds, and `tests/test_realistic.py` checks it against the seed and the
raw event with the same matching rules as the tools (phone digits equal, email equal in any case, name as a
case-insensitive substring):

| basis | What the test asserts |
|---|---|
| `contact` | The sender's phone or email matches exactly one client, the expected one |
| `name` | The name is in the event text and matches exactly one client of the expected tenant |
| `tenant_only` | The listed candidates (none, or two or more) are exactly the tenant's clients the name matches, and include every client of the tenant the sender matches |
| `none` | No tenant and no client |

How the tenant is told (`tenant_by`) is checked too:

- `line`: the call went to the tenant's number and the transcript names the tenant. The agent has no lookup from
  the dialed number, so the greeting is what tells it.
- `inbox`: the mail went to the tenant's own address. `intake@clientdesk.example` is shared by all three.
- `contact` or `name`: every client the sender or the name matches is at that tenant.
- `business`: the event names the tenant, as in "my policy with Harbor Line Insurance".

The tests cannot check the judgment that an event is spam, a wrong number or not a client's event at all, or
that a spoken name is evidence of its spelling. Here a homophone in a transcript is not evidence, which is why the
Stephen Clark caller spells "P H". So before the first live run, a separate reader (Opus, without the answer key)
labeled every event from the events and the seed alone, emulating the tools. It agreed on all 82. The calls it
found closest were a daughter writing for her mother (the client is the mother), the written spellings Katherine
and Sara (taken as evidence), and a tow yard asking about "a Garcia" (Harbor, no client).

## Data source and license

The call style is from CallCenterEN (AIxBlock,
[Hugging Face](https://huggingface.co/datasets/AIxBlock/92k-real-world-call-center-scripts-english),
[paper](https://arxiv.org/abs/2507.02958)), file `auto_insurance_customer_service_inbound.zip` (3,500 PII-redacted
transcripts), licensed CC BY-NC 4.0. The calls here are new text written in that style, not excerpts. Under that
license the split is for non-commercial use. The download lives only in the main checkout under
`agents/wip/archive/intake_v0/evals/.datasets/`, which git ignores. Mails use no dataset.

Most CallCenterEN auto-insurance calls are lead-generation quote calls rather than service calls to an existing
carrier. That is why the split has quote calls from people who are not clients yet, and why most of its service
calls are modeled on the few service calls in the set.

## Baseline

2026-12-08, 82 cases, one trial each (`baseline.json`). Run time 96 s wall clock at concurrency 4. The run cost
about $1.04 (82 x $0.0127).

| Model | k | Accuracy | Wrong tenant | Wrong client | No client | Unmatched | Seconds per event | Cost per event |
|---|---|---|---|---|---|---|---|---|
| `anthropic:claude-sonnet-5-5` | 1 | 1.00 | 0 | 0 | 0 | 0 | 4.5 | $0.0127 |

Every category scored 1.00. So a 600-client list and realistic wording did not make Sonnet 5.5 guess or miss: it
searched full names, noticed duplicates and stayed at the tenant when two clients fit. Compared with the default
split, cost per event rose about 20% ($0.0105 to $0.0127) and time about 10% (4.1 s to 4.5 s), from the longer
lookup results. The split is still useful as a regression check at scale and for cheaper models; an accuracy
estimate with headroom would need events where real ambiguity is harder to see, or a weaker model.

Building the split took this one live run.
