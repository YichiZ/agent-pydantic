"""Write `fixtures/realistic/seed.json`: the 3 tenants of fixtures/seed.json with 200 clients each, plus planted traps.

    uv run python -m agents.wip.archive.intake_v0.evals.realistic.make_seed

Deterministic: the same output, byte for byte, on every run. The traps are the explicit lists below; the rest is
random filler that never repeats a full name, phone or email.
"""

import json
import random
import re
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / 'fixtures' / 'realistic' / 'seed.json'
RANDOM_SEED = 20261208
PER_TENANT = 200
BUSINESSES_PER_TENANT = 40
NULL_RATE = 0.1  # of filler people, for email and for telephone, separately

TENANTS = [
    {'id': 't_harbor', 'name': 'Harbor Line Insurance', 'telephone': '+15550100100'},
    {'id': 't_cedar', 'name': 'Cedar Ridge Insurance', 'telephone': '+15550100200'},
    {'id': 't_summit', 'name': 'Summit Auto and Home', 'telephone': '+15550100300'},
]
ID_PREFIX = {'t_harbor': 'c_h', 't_cedar': 'c_c', 't_summit': 'c_s'}

# Planted traps.

# The same full name at two tenants, different people (different phone and email).
CROSS_TENANT_NAMES = [
    ('Maria Garcia', 't_harbor', 't_cedar'),
    ('James Smith', 't_harbor', 't_summit'),
    ('Linh Nguyen', 't_cedar', 't_summit'),
    ('David Kim', 't_harbor', 't_cedar'),
    ('Jennifer Brown', 't_cedar', 't_summit'),
    ('Michael Johnson', 't_harbor', 't_summit'),
    ('Anita Patel', 't_harbor', 't_cedar'),
    ('Robert Williams', 't_cedar', 't_summit'),
    ('Carlos Lopez', 't_harbor', 't_summit'),
    ('Emily Davis', 't_harbor', 't_cedar'),
    ('Kevin Tran', 't_cedar', 't_summit'),
    ('Laura Martinez', 't_harbor', 't_summit'),
    ('Daniel Lee', 't_harbor', 't_cedar'),
    ('Sarah Miller', 't_cedar', 't_summit'),
    ('Mohammed Ali', 't_harbor', 't_summit'),
]
# The same person at two tenants: same name and same email, different phones.
SAME_PERSON_TWO_TENANTS = [
    ('Priya Venkatesan', 'priya.venkatesan@example.com', 't_harbor', 't_cedar'),
    ('Tomas Herrera', 'therrera77@example.net', 't_cedar', 't_summit'),
    ('Grace Okafor', 'grace.okafor@example.org', 't_harbor', 't_summit'),
    ('Hannah Schultz', 'hannahs@example.com', 't_harbor', 't_summit'),
]
# The same full name twice within one tenant, different people.
TWIN_NAMES = [
    ('t_harbor', 'Robert Johnson'),
    ('t_harbor', 'Thi Nguyen'),
    ('t_cedar', 'Jose Hernandez'),
    ('t_cedar', 'Mary Smith'),
    ('t_summit', 'William Brown'),
    ('t_summit', 'Raj Patel'),
]
# Spelling variants, each a different person. Same tenant for the first three pairs, two tenants for the last two.
NEAR_DUPLICATES = [
    ('t_harbor', 'Jon Smith'), ('t_harbor', 'John Smith'),
    ('t_cedar', 'Katherine Moore'), ('t_cedar', 'Catherine Moore'),
    ('t_summit', 'Steven Clark'), ('t_summit', 'Stephen Clark'),
    ('t_summit', 'Ian McAllister'), ('t_harbor', 'Ian MacAllister'),
    ('t_cedar', 'Sara Lopez'), ('t_summit', 'Sarah Lopez'),
]
# Two people, same surname, one shared email; the last field: they also share one landline.
HOUSEHOLDS = [
    ('t_harbor', 'Garcia', 'Luis', 'Rosa', 'thegarcias@example.net', True),
    ('t_harbor', 'Nguyen', 'Bao', 'Mai', 'nguyenfamily@example.com', False),
    ('t_harbor', 'Patel', 'Vikram', 'Meera', 'thepatels@example.net', False),
    ('t_harbor', 'Johnson', 'Greg', 'Tanya', 'johnsonhome@example.org', True),
    ('t_harbor', 'Kim', 'Sung', 'Ji-woo', 'thekims@example.net', False),
    ('t_harbor', 'Russo', 'Anthony', 'Gina', 'russo.house@example.com', True),
    ('t_harbor', 'Brennan', 'Patrick', 'Colleen', 'thebrennans@example.net', False),
    ('t_cedar', 'Smith', 'Derek', 'Paula', 'thesmiths@example.net', True),
    ('t_cedar', 'Lopez', 'Hector', 'Marisol', 'lopezfamily@example.org', False),
    ('t_cedar', 'Williams', 'Andre', 'Keisha', 'thewilliamses@example.net', False),
    ('t_cedar', 'Kowalski', 'Piotr', 'Agnieszka', 'kowalski.home@example.com', True),
    ('t_cedar', 'Chen', 'Wei', 'Lin', 'thechens@example.net', False),
    ('t_cedar', 'Okonkwo', 'Chidi', 'Ngozi', 'okonkwos@example.org', True),
    ('t_cedar', 'Brown', 'Marcus', 'Denise', 'brownfamily@example.com', False),
    ('t_summit', 'Martinez', 'Javier', 'Elena', 'themartinezes@example.net', True),
    ('t_summit', 'Davis', 'Cody', 'Brianna', 'davishousehold@example.com', False),
    ('t_summit', 'Tran', 'Minh', 'Hoa', 'thetrans@example.net', True),
    ('t_summit', 'Schmidt', 'Karl', 'Ingrid', 'schmidt.family@example.org', False),
    ('t_summit', 'Haddad', 'Omar', 'Leila', 'thehaddads@example.net', False),
    ('t_summit', 'Garcia', 'Ramon', 'Lucia', 'garcia.casa@example.com', True),
]
# Two businesses of one family at one tenant, sharing the office phone or the office email.
BUSINESS_PAIRS = [
    ('t_harbor', 'Ortega Family Bakery LLC', 'Ortega Catering Co', 'phone'),
    ('t_harbor', 'Delgado Auto Repair', 'Delgado Tire & Wheel LLC', 'email'),
    ('t_cedar', 'Nakamura Plumbing Inc', 'Nakamura Heating & Cooling LLC', 'email'),
    ('t_cedar', 'Fischer Family Farm', 'Fischer Orchard Cider Co', 'phone'),
    ('t_summit', 'Brennan Roofing Co', 'Brennan Gutters LLC', 'phone'),
]
# One business name at two tenants with different suffixes; different businesses, different contacts.
REUSED_BUSINESSES = [
    ('Northside Roofing', 't_harbor', 'Co', 't_cedar', 'LLC'),
    ('Blue Fern Landscaping', 't_cedar', 'Inc', 't_summit', 'LLC'),
    ('Golden Crust Bakery', 't_summit', 'Inc', 't_harbor', 'LLC'),
    ('Riverbend Plumbing & Heating', 't_harbor', 'Inc', 't_summit', 'Co'),
]

# Filler vocabulary.

FIRST_NAMES = [
    'James', 'Mary', 'John', 'Patricia', 'Robert', 'Jennifer', 'Michael', 'Linda', 'William', 'Elizabeth', 'David',
    'Barbara', 'Richard', 'Susan', 'Joseph', 'Jessica', 'Thomas', 'Karen', 'Christopher', 'Nancy', 'Daniel', 'Lisa',
    'Matthew', 'Betty', 'Anthony', 'Sandra', 'Mark', 'Ashley', 'Donald', 'Kimberly', 'Steven', 'Donna', 'Andrew',
    'Michelle', 'Joshua', 'Carol', 'Kenneth', 'Amanda', 'Brian', 'Melissa', 'George', 'Deborah', 'Timothy', 'Rebecca',
    'Ronald', 'Laura', 'Jason', 'Cynthia', 'Ryan', 'Amy', 'Jacob', 'Angela', 'Gary', 'Shirley', 'Nicholas', 'Emma',
    'Eric', 'Brenda', 'Jonathan', 'Pamela', 'Justin', 'Nicole', 'Scott', 'Samantha', 'Brandon', 'Katherine', 'Tyler',
    'Christine', 'Aaron', 'Rachel', 'Jose', 'Maria', 'Juan', 'Carmen', 'Luis', 'Ana', 'Miguel', 'Sofia', 'Diego',
    'Gabriela', 'Alejandro', 'Valeria', 'Rafael', 'Ximena', 'Mateo', 'Camila', 'Thi', 'Linh', 'Huong', 'Duc', 'Anh',
    'Quang', 'Priya', 'Arjun', 'Neha', 'Sanjay', 'Kavya', 'Rohan', 'Deepa', 'Min-jun', 'Seo-yeon', 'Hyun', 'Yuna',
    'Wei', 'Mei', 'Jun', 'Xiao', 'Hiroshi', 'Yuki', 'Kenji', 'Aiko', 'Ahmed', 'Fatima', 'Omar', 'Aisha', 'Yusuf',
    'Layla', 'Hassan', 'Noor', 'Kwame', 'Ama', 'Chinedu', 'Adaeze', 'Tunde', 'Folake', 'DeShawn', 'Imani', 'Malik',
    'Tamika', 'Jamal', 'Keisha', 'Darnell', 'Aaliyah', 'Olga', 'Dmitri', 'Katarzyna', 'Tomasz', 'Ingrid', 'Lars',
    'Siobhan', 'Liam', 'Aoife', 'Declan', 'Giulia', 'Marco', 'Noah', 'Olivia', 'Ava', 'Ethan', 'Mia', 'Lucas',
    'Harper', 'Owen', 'Chloe', 'Caleb', 'Zoe', 'Wyatt', 'Nora', 'Isaac', 'Leah', 'Grayson', 'Hazel', 'Kai', 'Ruby',
]
# (surname, weight): common surnames repeat a lot.
SURNAMES = [
    ('Smith', 9), ('Johnson', 8), ('Williams', 7), ('Brown', 7), ('Jones', 6), ('Garcia', 8), ('Miller', 6),
    ('Davis', 6), ('Rodriguez', 6), ('Martinez', 6), ('Hernandez', 6), ('Lopez', 6), ('Gonzalez', 5), ('Wilson', 5),
    ('Anderson', 5), ('Thomas', 4), ('Taylor', 4), ('Moore', 4), ('Jackson', 4), ('Martin', 4), ('Lee', 5),
    ('Perez', 4), ('Thompson', 4), ('White', 4), ('Harris', 3), ('Sanchez', 3), ('Clark', 3), ('Ramirez', 3),
    ('Lewis', 3), ('Robinson', 3), ('Walker', 3), ('Young', 3), ('Allen', 3), ('King', 3), ('Wright', 3),
    ('Scott', 2), ('Torres', 3), ('Nguyen', 8), ('Tran', 4), ('Pham', 3), ('Le', 2), ('Patel', 7), ('Shah', 3),
    ('Singh', 4), ('Kumar', 3), ('Kim', 7), ('Park', 4), ('Choi', 2), ('Chen', 4), ('Wang', 4), ('Li', 2),
    ('Zhang', 3), ('Liu', 2), ('Yamamoto', 1), ('Tanaka', 1), ('Ali', 2), ('Khan', 3), ('Hassan', 1),
    ('Ibrahim', 1), ('Okafor', 1), ('Adeyemi', 1), ('Mensah', 1), ('Washington', 2), ('Jefferson', 1),
    ('Kowalski', 1), ('Nowak', 1), ('Ivanov', 1), ('Murphy', 2), ("O'Brien", 2), ('Kelly', 2), ('Sullivan', 2),
    ('Rossi', 1), ('Romano', 1), ('Schmidt', 1), ('Mueller', 1), ('Larsen', 1), ('Cohen', 2), ('Goldberg', 1),
    ('Rivera', 3), ('Flores', 3), ('Gomez', 2), ('Diaz', 3), ('Reyes', 2), ('Morales', 2), ('Cruz', 2),
    ('Bennett', 1), ('Hughes', 1), ('Foster', 1), ('Hayes', 1), ('Price', 1), ('Ward', 1), ('Brooks', 1),
    ('Fitzgerald', 1), ('Lindqvist', 1), ('Abernathy', 1), ('Castellanos', 1), ('Van der Berg', 1),
]
PLACES = ['Northside', 'Eastgate', 'Old Mill', 'Maple Street', 'Lakeview', 'Pine Hollow', 'Copper Kettle', 'Red Barn',
          'Three Oaks', 'Sunrise', 'Main Street', 'Westfield', 'Ironwood', 'Silver Creek', 'Hilltop', 'Bayside',
          'Prairie', 'Granite State', 'Twin Pines', 'Foxglove', 'Stonebridge', 'Elm Street', 'Lighthouse',
          'Willow Creek', 'Southside', 'Brightwater', 'Juniper']
REQUIRED_TRADES = ['Bakery'] * 3 + ['Roofing'] * 3 + ['Plumbing', 'Heating & Cooling', 'HVAC']
TRADES = ['Landscaping', 'Auto Repair', 'Dental', 'Cafe', 'Hardware', 'Electric', 'Pet Grooming', 'Florist',
          'Daycare', 'Painting', 'Construction', 'Tire & Auto', 'Taqueria', 'Nail Salon', 'Dry Cleaners', 'Fitness',
          'Brewing', 'Veterinary Clinic', 'Accounting', 'Realty', 'Movers', 'Pharmacy', 'Farm', 'Machine Shop',
          'Print Shop', 'Barbershop', 'Pizzeria', 'Plumbing', 'HVAC', 'Bakery', 'Roofing', 'Cleaning Services']
SUFFIXES = ['LLC', 'Co', 'Inc', '']
PERSONAL_DOMAINS = ['example.com', 'example.net', 'example.org']
NICKNAMES = {'Robert': 'bob', 'William': 'bill', 'Richard': 'rick', 'James': 'jim', 'Michael': 'mike',
             'Elizabeth': 'liz', 'Katherine': 'kate', 'Christopher': 'chris', 'Patricia': 'trish', 'Jennifer': 'jen',
             'Anthony': 'tony', 'Daniel': 'dan', 'Matthew': 'matt', 'Alejandro': 'alex', 'Samantha': 'sam'}


def slug(text: str, sep: str = '') -> str:
    return re.sub(r'[^a-z0-9]+', sep, text.lower().replace("'", '')).strip(sep)


class Builder:
    def __init__(self) -> None:
        self.rng = random.Random(RANDOM_SEED)
        self.phones: set[str] = set()
        self.emails: set[str] = set()
        self.names: set[str] = set()  # full names used so far; filler never repeats one
        self.clients: dict[str, list[dict]] = {t['id']: [] for t in TENANTS}
        self.businesses = {t['id']: 0 for t in TENANTS}

    def add(self, tenant: str, name: str, telephone: str | None, email: str | None) -> None:
        self.names.add(name)
        self.clients[tenant].append({'name': name, 'telephone': telephone, 'email': email})

    def phone(self) -> str:
        while True:  # 7 digits starting 2-9: never +155500.. or +155501.., so no clash with fixtures/seed.json
            number = f'+1555{self.rng.randint(2000000, 9999999)}'
            if number not in self.phones:
                self.phones.add(number)
                return number

    def claim_email(self, email: str) -> str:
        if email in self.emails:
            raise ValueError(f'{email} is already taken')
        self.emails.add(email)
        return email

    def person_email(self, name: str) -> str:
        first_name, last_name = name.split(' ', 1)
        first, last = slug(first_name), slug(last_name)
        nick = NICKNAMES.get(first_name, first)
        domain = self.rng.choice(PERSONAL_DOMAINS)
        local = self.rng.choice([f'{first}.{last}', f'{first[0]}{last}', f'{nick}{self.rng.randint(1, 99)}',
                                 f'{first}{last[0]}{self.rng.randint(70, 99)}', f'{nick}.{last}'])
        while f'{local}@{domain}' in self.emails:
            local += str(self.rng.randint(0, 9))
        return self.claim_email(f'{local}@{domain}')

    def person(self, tenant: str, name: str, email: str | None = None) -> None:
        self.add(tenant, name, self.phone(), email or self.person_email(name))

    def business(self, tenant: str, name: str, telephone: str | None = None, email: str | None = None) -> None:
        self.businesses[tenant] += 1
        self.add(tenant, name, telephone or self.phone(), email or self.business_email(name))

    def business_email(self, name: str) -> str:
        local = self.rng.choice(['office', 'info', 'hello', 'contact'])
        domain = slug(re.sub(r' (LLC|Co|Inc)$', '', name), '-')
        if f'{local}@{domain}.example' in self.emails:  # the same name at another tenant: a different business
            domain = slug(name, '-')
        return self.claim_email(f'{local}@{domain}.example')

    def plant(self) -> None:
        for name, *tenants in CROSS_TENANT_NAMES:
            for tenant in tenants:
                self.person(tenant, name)
        for name, email, *tenants in SAME_PERSON_TWO_TENANTS:
            self.claim_email(email)
            for tenant in tenants:
                self.person(tenant, name, email)
        for tenant, name in TWIN_NAMES:
            self.person(tenant, name)
            self.person(tenant, name)
        for tenant, name in NEAR_DUPLICATES:
            self.person(tenant, name)
        for tenant, surname, first_a, first_b, email, shared_landline in HOUSEHOLDS:
            self.claim_email(email)
            landline = self.phone() if shared_landline else None
            for first in (first_a, first_b):
                self.add(tenant, f'{first} {surname}', landline or self.phone(), email)
        for tenant, name_a, name_b, shared in BUSINESS_PAIRS:
            office_phone = self.phone() if shared == 'phone' else None
            family = slug(name_a.split()[0])
            office_email = self.claim_email(f'office@{family}family.example') if shared == 'email' else None
            for name in (name_a, name_b):
                self.business(tenant, name, office_phone, office_email)
        for base, tenant_a, suffix_a, tenant_b, suffix_b in REUSED_BUSINESSES:
            self.business(tenant_a, f'{base} {suffix_a}')
            self.business(tenant_b, f'{base} {suffix_b}')

    def fill(self, tenant: str) -> None:
        trades = REQUIRED_TRADES + [self.rng.choice(TRADES) for _ in range(BUSINESSES_PER_TENANT)]
        for trade in trades[:BUSINESSES_PER_TENANT - self.businesses[tenant]]:
            self.business(tenant, self.business_name(trade))
        surnames, weights = zip(*SURNAMES)
        while len(self.clients[tenant]) < PER_TENANT:
            name = f'{self.rng.choice(FIRST_NAMES)} {self.rng.choices(surnames, weights)[0]}'
            if name in self.names:
                continue
            roll = self.rng.random()
            self.add(tenant, name, None if roll < NULL_RATE else self.phone(),
                     None if NULL_RATE <= roll < 2 * NULL_RATE else self.person_email(name))

    def business_name(self, trade: str) -> str:
        while True:
            owner = self.rng.choice(SURNAMES)[0]
            possessive = owner + ("'" if owner.endswith('s') else "'s")
            prefix = self.rng.choice([owner, f'{owner} Family', possessive, self.rng.choice(PLACES)])
            name = f'{prefix} {trade} {self.rng.choice(SUFFIXES)}'.strip()
            if name not in self.names and not any(name.startswith(base) for base, *_ in REUSED_BUSINESSES):
                return name

    def seed(self) -> dict:
        self.plant()
        clients = []
        for tenant in TENANTS:
            self.fill(tenant['id'])
            group = self.clients[tenant['id']]
            self.rng.shuffle(group)
            clients += [{'id': f'{ID_PREFIX[tenant["id"]]}{n:03d}', 'tenant_id': tenant['id'], **client}
                        for n, client in enumerate(group, 1)]
        return {'tenants': TENANTS, 'clients': clients}


def build() -> dict:
    return Builder().seed()


def render(seed: dict) -> str:
    """Like fixtures/seed.json: one record per line."""
    def rows(items: list[dict]) -> str:
        return ',\n'.join(f'    {json.dumps(item)}' for item in items)
    return f'{{\n  "tenants": [\n{rows(seed["tenants"])}\n  ],\n  "clients": [\n{rows(seed["clients"])}\n  ]\n}}\n'


if __name__ == '__main__':
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(build()))
    print(f'wrote {OUT}')
