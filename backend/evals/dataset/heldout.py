"""
A held-out set of synthetic claim documents, written from different templates.

The main set (evals/dataset/documents.py) is in-sample for several choices:
the keyword classifier's lists and both retrieval fixes (exact document
numbers, neighbouring chunks) were revised after looking at its failures.
This module builds a smaller set with the same families, ground-truth schema
and generator helpers, but everything a reader sees is new: its own seed,
people, hospitals, insurers, diagnoses, field labels, section order and
identifier formats, two layouts per family (one of them prose), and new
question wording. Every page says it is fictional; phone numbers use the
555-0100 to 555-0199 range; no identifier uses the NPI or SSN formats.

30 documents from 12 patient episodes:
- 12 invoices: an itemized statement (charges first, patient details last)
  and a billing letter;
- 6 medical reports: a SOAP clinic note and a specialist's consultation letter;
- 6 discharge summaries: a two-page discharge record (dates and medicines on
  page 2) and a one-page letter to the family doctor;
- 6 policy documents: a certificate of coverage and a plan letter.

"kind" is the family, as in the main set; "template" names the layout.
Document numbers come in the shapes real billing and records systems use:
digits only (8-digit account numbers, 7-digit encounter numbers), letters and
digits without a separator (visit numbers such as V12345678, member IDs such
as LWK12345678) and references with separators (HB/2026/04187, OPD/26/4127,
IP-26-04417). Member IDs are also printed on the patient's other documents.

The questions keep the main set's three styles (identifier, descriptive,
paraphrase) plus unanswerable ones about facts no document states. The
templates and questions were written before any suite ran on them; changing
them, or the application, to fit this set's results would make it in-sample.
"""

import random
import textwrap
from datetime import date, timedelta
from typing import Any

from faker import Faker

from evals.dataset.documents import (
    LINE_WIDTH,
    MONTHS,
    Episode,
    Inpatient,
    Outpatient,
    _fields,
    _question,
    _Unique,
    long_date,
    money,
    split_amount,
)

HELDOUT_SEED = 58219
DISCLAIMER = "Fictional record made for software testing: every person, organization and number on it is invented."
MAX_LINES_PER_PAGE = 50  # the renderer fits 52 lines of 14 pt on a US Letter page

HOSPITALS = (
    "Saltcairn Regional Medical Center",
    "Otterbrae General Hospital",
    "Saffronmere Community Hospital",
    "Hollyvane Medical Center",
    "Brindlecove Infirmary",
    "Ashtarn Valley Hospital",
    "Peregrine Shoals Medical Center",
    "Moonrake Point Hospital",
)
INSURERS = (  # name, member ID prefix
    ("Lanternwick Health Cooperative", "LWK"),
    ("Thimbleleaf Assurance Company", "TLA"),
    ("Marrowfen Mutual Health", "MFM"),
)
PLAN_TYPES = ("Essential PPO", "Value HMO", "Choice EPO", "Saver HSA", "Select PPO")
STATES = ("ME", "VT", "NH", "NM", "AZ", "NV", "UT", "MI", "WI", "IA", "MO", "KY")
AREA_CODES = ("207", "802", "603", "505", "602", "775", "801", "616", "608", "515", "314", "502")  # one per state
OTHER_PROBLEMS = ("none recorded", "essential hypertension", "type 2 diabetes mellitus", "osteoarthritis of both knees")

OUTPATIENT = (
    Outpatient("N39.0", "Urinary tract infection, site not specified", (160, 520),
               "Burning on urination and urinary frequency for two days, without fever or flank pain.",
               "Nitrofurantoin 100 mg twice daily for five days; urine culture sent and to be followed up.",
               ("Established patient visit", "Urinalysis with microscopy", "Urine culture")),
    Outpatient("H66.92", "Otitis media, unspecified, left ear", (140, 480),
               "Left ear pain and muffled hearing since a head cold a week ago.",
               "Amoxicillin 875 mg twice daily for ten days; recheck the ear drum in two weeks.",
               ("Established patient visit", "Otoscopic examination", "Clinic-dispensed medicine")),
    Outpatient("M17.11", "Unilateral primary osteoarthritis, right knee", (320, 1900),
               "Right knee pain on stairs and stiffness after sitting, slowly worse over six months.",
               "Home exercise program and naproxen 500 mg with food as needed; steroid injection if no better "
               "in six weeks.",
               ("New patient consultation", "Knee radiographs, three views", "Physical therapy referral")),
    Outpatient("K21.9", "Gastro-esophageal reflux disease without esophagitis", (180, 760),
               "Burning chest discomfort after meals and at night for about two months.",
               "Omeprazole 20 mg daily before breakfast for eight weeks; no food within three hours of bedtime.",
               ("New patient consultation", "Clinic-dispensed medicine")),
    Outpatient("S93.401A", "Sprain of unspecified ligament of right ankle, initial encounter", (260, 1400),
               "Swelling and pain of the right ankle after twisting it on a trail run the day before.",
               "Rest, ice, compression and elevation; walking boot for two weeks, walking as comfort allows.",
               ("Walk-in clinic visit", "Ankle radiographs, three views", "Walking boot")),
    Outpatient("E78.5", "Hyperlipidemia, unspecified", (150, 640),
               "A high cholesterol result from a workplace screening, with no chest pain or other symptoms.",
               "Atorvastatin 20 mg nightly; repeat the lipid panel and liver tests in twelve weeks.",
               ("Established patient visit", "Lipid panel", "Comprehensive metabolic panel")),
)
DEPARTMENTS = {  # the clinic that writes a consultation letter for each outpatient condition
    "N39.0": "Urology", "H66.92": "Otolaryngology", "M17.11": "Orthopedics",
    "K21.9": "Gastroenterology", "S93.401A": "Sports Medicine", "E78.5": "Preventive Cardiology",
}

# Each course starts with a verb, so it reads as a note ("Presented with ...") and after a name in a letter.
INPATIENT = (
    Inpatient("K85.90", "Acute pancreatitis without necrosis or infection, unspecified", (9000, 26000), (3, 6),
              "Presented with upper abdominal pain spreading to the back, vomiting and a raised lipase, and was "
              "managed with bowel rest, intravenous fluids and pain relief; food was reintroduced once the pain "
              "settled.",
              "Ondansetron 4 mg every 8 hours as needed for nausea",
              ("Semi-private accommodation", "Laboratory services", "CT abdomen and pelvis", "Pharmacy and IV fluids")),
    Inpatient("J44.1", "Chronic obstructive pulmonary disease with (acute) exacerbation", (7000, 21000), (3, 7),
              "Presented with worsening breathlessness and wheeze after a chest cold, and was treated with "
              "nebulized bronchodilators, oral steroids and antibiotics; supplemental oxygen was stopped on day "
              "three.",
              "Prednisone 40 mg daily for 5 days",
              ("Semi-private accommodation", "Respiratory therapy", "Chest radiograph", "Pharmacy and IV fluids")),
    Inpatient("I63.9", "Cerebral infarction, unspecified", (18000, 52000), (3, 6),
              "Presented with sudden weakness of the left arm. An MRI showed a small stroke, antiplatelet "
              "treatment was started, and physical and occupational therapy began on the second day.",
              "Aspirin 81 mg daily",
              ("Step-down unit accommodation", "MRI brain", "Therapy services", "Laboratory services")),
    Inpatient("N10", "Acute pyelonephritis", (6000, 17000), (2, 5),
              "Presented with fever, right flank pain and vomiting, and received intravenous antibiotics until "
              "the fever settled and eating and drinking were back to normal.",
              "Ciprofloxacin 500 mg twice daily for 7 days",
              ("Semi-private accommodation", "Laboratory services", "Renal ultrasound", "Pharmacy and IV fluids")),
    Inpatient("I50.9", "Heart failure, unspecified", (11000, 34000), (3, 8),
              "Presented with leg swelling and breathlessness when lying flat. Intravenous diuretics removed "
              "about four liters of fluid, and the regular medicines were adjusted.",
              "Furosemide 40 mg each morning",
              ("Telemetry unit accommodation", "Echocardiogram", "Laboratory services", "Pharmacy and IV fluids")),
    Inpatient("K57.32", "Diverticulitis of large intestine without perforation or abscess without bleeding",
              (8000, 23000), (2, 5),
              "Presented with left lower abdominal pain and fever. A CT scan showed uncomplicated diverticulitis, "
              "which was treated with intravenous antibiotics and a clear liquid diet that was then advanced.",
              "Metronidazole 500 mg three times daily for 7 days",
              ("Semi-private accommodation", "CT abdomen and pelvis", "Laboratory services", "Pharmacy and IV fluids")),
)

# Unanswerable questions: (template, wording, a term no held-out document contains).
UNANSWERABLE = {
    "itemized_statement": ("What discount for prompt payment was applied to account {ref}?", "discount"),
    "billing_letter": ("What interest is charged on late payment under reference {ref}?", "interest"),
    "soap_note": ("What was the patient's weight at visit {ref}?", "weight"),
    "consult_letter": ("What was the patient's weight according to the letter with reference {ref}?", "weight"),
    "discharge_record": ("What blood type is recorded for the patient on admission {ref}?", "blood type"),
    "discharge_letter": ("What blood type is recorded for the patient on encounter {ref}?", "blood type"),
    "coverage_certificate": ("What monthly premium does member {ref} pay?", "premium"),
    "plan_letter": ("What monthly premium does member {ref} pay?", "premium"),
}


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------
def short_us(value: date) -> str:
    """3/7/2026"""
    return f"{value.month}/{value.day}/{value.year}"


def abbreviated(value: date) -> str:
    """Mar 7, 2026"""
    return f"{MONTHS[value.month - 1][:3]} {value.day}, {value.year}"


def day_month(value: date) -> str:
    """7 Mar 2026"""
    return f"{value.day} {MONTHS[value.month - 1][:3]} {value.year}"


def plain_amount(cents: int) -> str:
    """1,234.56 (an amount column without the currency sign)"""
    return f"{cents // 100:,}.{cents % 100:02d}"


def dollars(cents: int) -> str:
    """$2,000 (whole dollars, as plan documents print them)"""
    return f"${cents // 100:,}"


def wrap(text: str) -> list[str]:
    """Lines of at most LINE_WIDTH characters, never broken at a hyphen or inside a word.

    (The main set's wrap may break "out-of-pocket" or "IP-26-04417" at a hyphen, which would split a printed
    value across lines.)
    """
    return textwrap.wrap(text, LINE_WIDTH, break_on_hyphens=False, break_long_words=False)


def _lower_first(text: str) -> str:
    return text[0].lower() + text[1:]


def _days(count: int) -> str:
    return f"{count} day{'s' if count != 1 else ''}"


def _page(lines: list[str]) -> list[str]:
    """Wrap any line wider than the renderer's measure and check the page fits."""
    page = [part for line in lines for part in (wrap(line) if len(line) > LINE_WIDTH else [line])]
    if len(page) > MAX_LINES_PER_PAGE:
        raise ValueError(f"page has {len(page)} lines, more than {MAX_LINES_PER_PAGE}")
    return page


def _phone(rng: random.Random, area: str) -> str:
    return f"({area}) 555-01{rng.randint(0, 99):02d}"


# ---------------------------------------------------------------------------
# People, places and episodes
# ---------------------------------------------------------------------------
def _address(rng: random.Random, fake: Faker) -> tuple[str, str]:
    """A street address and the matching area code."""
    state = rng.randrange(len(STATES))
    street = f"{fake.building_number()} {fake.street_name()}"
    return f"{street}, {fake.city()}, {STATES[state]} {fake.zipcode()}", AREA_CODES[state]


def _world(rng: random.Random, fake: Faker):
    hospitals = []
    for name in HOSPITALS:
        address, area = _address(rng, fake)
        hospitals.append({"name": name, "address": address, "phone": _phone(rng, area)})
    insurers = []
    for name, prefix in INSURERS:
        address, area = _address(rng, fake)
        insurers.append({"name": name, "prefix": prefix, "address": address, "phone": _phone(rng, area)})
    provider_numbers = _Unique()
    physicians = []
    for index in range(10):
        first, last = fake.first_name(), fake.last_name()
        physicians.append({
            "name": f"{first} {last}",
            "last": last,
            "credential": rng.choice(("MD", "MD", "DO")),
            "provider_id": provider_numbers.draw(lambda: f"PN{rng.randint(100000, 999999)}"),
            "hospital": HOSPITALS[index % len(HOSPITALS)],
        })
    return hospitals, insurers, physicians


def _episodes(rng: random.Random, fake: Faker, hospitals, insurers, physicians, count: int = 12) -> list[Episode]:
    names, members, claims = _Unique(), _Unique(), _Unique()
    outpatient, inpatient = list(OUTPATIENT), list(INPATIENT)
    rng.shuffle(outpatient)
    rng.shuffle(inpatient)
    episodes = []
    for index in range(count):
        is_inpatient = index % 2 == 1
        condition = (inpatient if is_inpatient else outpatient)[index // 2]
        physician = physicians[rng.randrange(len(physicians))]
        hospital = next(h for h in hospitals if h["name"] == physician["hospital"])
        insurer = insurers[rng.randrange(len(insurers))]
        service_date = date(2026, 2, 2) + timedelta(days=rng.randint(0, 210))
        discharge = service_date + timedelta(days=rng.randint(*condition.stay_range)) if is_inpatient else None
        low, high = condition.cost_range
        total = rng.randint(low * 100, high * 100)
        amounts = split_amount(total, len(condition.items), rng)
        episodes.append(Episode(
            patient=names.draw(lambda: f"{fake.first_name()} {fake.last_name()}"),
            insurer=insurer["name"],
            policy_number=members.draw(lambda p=insurer["prefix"]: f"{p}{rng.randint(10000000, 99999999)}"),
            claim_number=claims.draw(lambda: f"26-{rng.randint(1000, 9999)}-{rng.randint(10000, 99999)}"),
            hospital=hospital,
            physician=physician,
            condition=condition,
            service_date=service_date,
            discharge_date=discharge,
            total_cents=total,
            items=list(zip(condition.items, amounts, strict=True)),
        ))
    return episodes


def _first_last(patient: str) -> tuple[str, str]:
    first, last = patient.split(" ", 1)
    return first, last


def _last_first_upper(patient: str) -> str:
    first, last = _first_last(patient)
    return f"{last.upper()}, {first.upper()}"


# ---------------------------------------------------------------------------
# Invoices
# ---------------------------------------------------------------------------
def _itemized_statement(episode: Episode, account: str, rng: random.Random) -> dict[str, Any]:
    hospital, doctor, condition = episode.hospital, episode.physician, episode.condition
    inpatient = episode.discharge_date is not None
    issued = (episode.discharge_date or episode.service_date) + timedelta(days=rng.randint(4, 12))
    stay = (episode.discharge_date - episode.service_date).days if inpatient else 0
    rows = [  # inpatient charges are dated across the stay
        f"{short_us(episode.service_date + timedelta(days=min(position, stay)))} | {item} | {plain_amount(cents)}"
        for position, (item, cents) in enumerate(episode.items)
    ]
    dates = (f"Inpatient stay {short_us(episode.service_date)} to {short_us(episode.discharge_date)}" if inpatient
             else f"Outpatient visit {short_us(episode.service_date)}")
    lines = [
        hospital["name"],
        f"Patient Financial Services | {hospital['address']}",
        f"Billing questions {hospital['phone']}",
        "",
        "ITEMIZED STATEMENT OF SERVICES",
        f"Account no. {account}",
        f"Statement date {short_us(issued)}",
        "",
        "Service date | Description | Amount (USD)",
        *rows,
        "",
        f"Total charges {money(episode.total_cents)}",
        "Payments and adjustments $0.00",
        f"Balance {money(episode.total_cents)}",
        "",
        "PATIENT AND COVERAGE DETAILS",
        f"Patient {_last_first_upper(episode.patient)}",
        f"Health plan {episode.insurer}, member ID {episode.policy_number}",
        f"Plan claim reference {episode.claim_number}",
        f"Treating clinician {doctor['name']}, {doctor['credential']} (provider no. {doctor['provider_id']})",
        f"Primary diagnosis {condition.code} {condition.description}",
        dates,
        "",
        *wrap("We have sent these charges to your health plan. Your plan will tell you what it covers, and we will "
              "send a new statement for any amount that remains."),
        "",
        DISCLAIMER,
    ]
    fields = _fields(
        policy_number=episode.policy_number,
        claim_number=episode.claim_number,
        patient_name=episode.patient,
        diagnosis=f"{condition.description} ({condition.code})",
        treatment_cost=episode.total_cents / 100,
        hospital_name=hospital["name"],
        hospital_address=hospital["address"],
        provider_id=doctor["provider_id"],
        date_of_service=episode.service_date.isoformat(),
        date_of_admission=episode.service_date.isoformat() if inpatient else None,
        date_of_discharge=episode.discharge_date.isoformat() if inpatient else None,
    )
    printed = {
        **fields,
        "patient_name": _last_first_upper(episode.patient),
        "diagnosis": f"{condition.code} {condition.description}",
        "treatment_cost": money(episode.total_cents),
        "date_of_service": short_us(episode.service_date),
        "date_of_admission": short_us(episode.service_date) if inpatient else None,
        "date_of_discharge": short_us(episode.discharge_date) if inpatient else None,
    }
    return {"kind": "invoice", "document_class": "invoice", "template": "itemized_statement", "reference": account,
            "pages": [lines], "fields": fields, "printed": printed}


def _billing_letter(episode: Episode, reference: str, rng: random.Random, fake: Faker) -> dict[str, Any]:
    hospital, doctor, condition = episode.hospital, episode.physician, episode.condition
    inpatient = episode.discharge_date is not None
    written = (episode.discharge_date or episode.service_date) + timedelta(days=rng.randint(4, 12))
    care = (f"your hospital stay from {long_date(episode.service_date)} to {long_date(episode.discharge_date)}"
            if inpatient else f"your visit on {long_date(episode.service_date)}")
    diagnosis = f"{_lower_first(condition.description)} ({condition.code})"
    lines = [
        hospital["name"],
        f"{hospital['address']} | {hospital['phone']}",
        "",
        long_date(written),
        f"Our ref: {reference}",
        "",
        episode.patient,
        "",
        f"Dear {episode.patient},",
        "",
        *wrap(f"Thank you for choosing {hospital['name']}. This letter sets out the charges for {care}, when "
              f"Dr. {doctor['name']} treated you for {diagnosis}."),
        "",
        "The services you received were:",
        *(f"- {item}: {money(cents)}" for item, cents in episode.items),
        "",
        *wrap(f"Together these charges come to {money(episode.total_cents)}. We have sent a claim to "
              f"{episode.insurer} for member ID {episode.policy_number}, and the plan's claim number is "
              f"{episode.claim_number}. When the plan has processed the claim, we will write to you about any "
              "amount that is still yours to pay."),
        "",
        *wrap(f"If you have a question about these charges, please call us on {hospital['phone']}."),
        "",
        "Sincerely,",
        "",
        f"{fake.first_name()} {fake.last_name()}",
        "Patient Accounts Office",
        "",
        DISCLAIMER,
    ]
    fields = _fields(
        policy_number=episode.policy_number,
        claim_number=episode.claim_number,
        patient_name=episode.patient,
        diagnosis=f"{condition.description} ({condition.code})",
        treatment_cost=episode.total_cents / 100,
        hospital_name=hospital["name"],
        hospital_address=hospital["address"],
        date_of_service=episode.service_date.isoformat(),
        date_of_admission=episode.service_date.isoformat() if inpatient else None,
        date_of_discharge=episode.discharge_date.isoformat() if inpatient else None,
    )
    printed = {
        **fields,
        "diagnosis": diagnosis,
        "treatment_cost": money(episode.total_cents),
        "date_of_service": long_date(episode.service_date),
        "date_of_admission": long_date(episode.service_date) if inpatient else None,
        "date_of_discharge": long_date(episode.discharge_date) if inpatient else None,
    }
    return {"kind": "invoice", "document_class": "invoice", "template": "billing_letter", "reference": reference,
            "pages": [lines], "fields": fields, "printed": printed}


# ---------------------------------------------------------------------------
# Medical reports
# ---------------------------------------------------------------------------
def _vitals(rng: random.Random) -> dict[str, str]:
    systolic = rng.randint(106, 154)
    return {
        "blood_pressure": f"{systolic}/{rng.randint(62, min(96, systolic - 30))} mmHg",
        "pulse": str(rng.randint(56, 98)),
        "temperature": rng.choice(("97.7", "98.1", "98.4", "98.9", "99.3")),
        "saturation": str(rng.randint(95, 99)),
    }


def _soap_note(episode: Episode, visit: str, rng: random.Random) -> dict[str, Any]:
    hospital, doctor, condition = episode.hospital, episode.physician, episode.condition
    vitals = _vitals(rng)
    seen = abbreviated(episode.service_date)
    lines = [
        f"{hospital['name']} - Primary Care Clinic",
        f"{hospital['address']} | {hospital['phone']}",
        "",
        "CLINIC VISIT NOTE",
        f"Visit no. {visit}",
        f"Seen {seen} by {doctor['name']}, {doctor['credential']} (provider no. {doctor['provider_id']})",
        f"Patient {episode.patient} | Coverage {episode.insurer}, ID {episode.policy_number}",
        "",
        "SUBJECTIVE",
        *wrap(condition.complaint),
        "",
        "OBJECTIVE",
        *wrap(f"BP {vitals['blood_pressure']}, pulse {vitals['pulse']}/min, temperature {vitals['temperature']} F, "
              f"oxygen saturation {vitals['saturation']}% on room air. Alert, comfortable and well hydrated."),
        "",
        "ASSESSMENT",
        f"{condition.description} - ICD-10 {condition.code}",
        "",
        "PLAN",
        *wrap(f"{condition.plan} Return visit in {rng.choice((2, 3, 4, 6))} weeks, or sooner if symptoms worsen."),
        "",
        f"Electronically signed by {doctor['name']}, {doctor['credential']} on {seen}",
        "",
        DISCLAIMER,
    ]
    fields = _fields(
        policy_number=episode.policy_number,
        patient_name=episode.patient,
        diagnosis=f"{condition.description} ({condition.code})",
        hospital_name=hospital["name"],
        hospital_address=hospital["address"],
        provider_id=doctor["provider_id"],
        date_of_service=episode.service_date.isoformat(),
    )
    printed = {**fields, "diagnosis": f"{condition.description} - ICD-10 {condition.code}", "date_of_service": seen}
    return {"kind": "medical_report", "document_class": "medical_report", "template": "soap_note",
            "reference": visit, "pages": [lines], "fields": fields, "printed": printed,
            "blood_pressure": vitals["blood_pressure"]}


def _consult_letter(episode: Episode, reference: str, rng: random.Random, fake: Faker) -> dict[str, Any]:
    hospital, doctor, condition = episode.hospital, episode.physician, episode.condition
    first, _ = _first_last(episode.patient)
    department = DEPARTMENTS[condition.code]
    vitals = _vitals(rng)
    referrer_first, referrer_last = fake.first_name(), fake.last_name()
    written = episode.service_date + timedelta(days=rng.randint(1, 6))
    diagnosis = f"{_lower_first(condition.description)} (ICD-10 {condition.code})"
    lines = [
        hospital["name"],
        f"Department of {department}",
        f"{hospital['address']} | {hospital['phone']}",
        "",
        long_date(written),
        f"Ref. {reference}",
        "",
        f"Dr. {referrer_first} {referrer_last}",
        "",
        f"Dear Dr. {referrer_last},",
        "",
        f"Re: {episode.patient} ({episode.insurer}, member {episode.policy_number})",
        "",
        *wrap(f"Thank you for referring {episode.patient}, whom I saw in the {department.lower()} clinic on "
              f"{long_date(episode.service_date)}. {first} told me about {_lower_first(condition.complaint)}"),
        "",
        *wrap(f"On examination the blood pressure was {vitals['blood_pressure']} and the pulse {vitals['pulse']} "
              f"beats per minute, with a temperature of {vitals['temperature']} F."),
        "",
        *wrap(f"My impression is {diagnosis}. I have recommended the following: {condition.plan}"),
        "",
        *wrap(f"I have not booked a further appointment, but I would be glad to see {first} again if things do "
              "not settle."),
        "",
        "Yours sincerely,",
        "",
        f"{doctor['name']}, {doctor['credential']}",
        f"Division of {department}",
        "",
        DISCLAIMER,
    ]
    fields = _fields(
        policy_number=episode.policy_number,
        patient_name=episode.patient,
        diagnosis=f"{condition.description} ({condition.code})",
        hospital_name=hospital["name"],
        hospital_address=hospital["address"],
        date_of_service=episode.service_date.isoformat(),
    )
    printed = {**fields, "diagnosis": diagnosis, "date_of_service": long_date(episode.service_date)}
    return {"kind": "medical_report", "document_class": "medical_report", "template": "consult_letter",
            "reference": reference, "pages": [lines], "fields": fields, "printed": printed,
            "blood_pressure": vitals["blood_pressure"]}


# ---------------------------------------------------------------------------
# Discharge summaries
# ---------------------------------------------------------------------------
def _discharge_record(episode: Episode, admission: str, rng: random.Random) -> dict[str, Any]:
    hospital, doctor, condition = episode.hospital, episode.physician, episode.condition
    stay = (episode.discharge_date - episode.service_date).days
    patient = _last_first_upper(episode.patient)
    admitted = f"Admitted {day_month(episode.service_date)}"
    discharged = f"discharged {day_month(episode.discharge_date)}"
    first = [
        hospital["name"],
        f"Inpatient Services | {hospital['address']} | {hospital['phone']}",
        "",
        "INPATIENT DISCHARGE RECORD",
        f"Admission no. {admission}",
        f"Patient {patient}",
        f"Coverage {episode.insurer}, member {episode.policy_number}",
        f"Responsible clinician {doctor['name']}, {doctor['credential']} (provider no. {doctor['provider_id']})",
        "",
        "DIAGNOSES",
        f"Primary: {condition.description} [{condition.code}]",
        f"Other active problems: {rng.choice(OTHER_PROBLEMS)}",
        "",
        "CLINICAL COURSE",
        *wrap(condition.course),
        "",
        DISCLAIMER,
    ]
    second = [
        hospital["name"],
        f"Discharge record {admission} | {patient} | page 2 of 2",
        "",
        "DISCHARGE DETAILS",
        f"{admitted}; {discharged} to {rng.choice(('home', 'home with family support'))}.",
        f"Length of hospitalization: {_days(stay)}",
        f"Medicines to continue at home: {condition.medication}.",
        *wrap(f"Next appointment: family doctor within {rng.choice((5, 7, 10))} days; bring this record to the visit."),
        *wrap("Advice given: build up activity gradually and seek urgent care for fever, new pain or breathlessness."),
        "",
        DISCLAIMER,
    ]
    fields = _fields(
        policy_number=episode.policy_number,
        patient_name=episode.patient,
        diagnosis=f"{condition.description} ({condition.code})",
        hospital_name=hospital["name"],
        hospital_address=hospital["address"],
        provider_id=doctor["provider_id"],
        date_of_admission=episode.service_date.isoformat(),
        date_of_discharge=episode.discharge_date.isoformat(),
    )
    printed = {
        **fields,
        "patient_name": patient,
        "diagnosis": f"{condition.description} [{condition.code}]",
        "date_of_admission": day_month(episode.service_date),
        "date_of_discharge": day_month(episode.discharge_date),
    }
    return {"kind": "discharge_summary", "document_class": "discharge_summary", "template": "discharge_record",
            "reference": admission, "pages": [first, second], "fields": fields, "printed": printed,
            "length_of_stay": stay, "stay_text": f"hospitalization: {_days(stay)}",
            "admitted_text": admitted, "discharged_text": discharged}


def _discharge_letter(episode: Episode, encounter: str, rng: random.Random, fake: Faker) -> dict[str, Any]:
    hospital, doctor, condition = episode.hospital, episode.physician, episode.condition
    stay = (episode.discharge_date - episode.service_date).days
    first, _ = _first_last(episode.patient)
    family_first, family_last = fake.first_name(), fake.last_name()
    written = episode.discharge_date + timedelta(days=rng.randint(1, 3))
    diagnosis = f"{_lower_first(condition.description)} ({condition.code})"
    admitted = f"admitted under my care on {long_date(episode.service_date)}"
    went_home = f"went home on {long_date(episode.discharge_date)}"
    lines = [
        hospital["name"],
        "Hospital Medicine Service",
        f"{hospital['address']} | {hospital['phone']}",
        "",
        long_date(written),
        f"Encounter no. {encounter}",
        "",
        f"Dr. {family_first} {family_last}",
        "",
        f"Dear Dr. {family_last},",
        "",
        f"Re: {episode.patient}, {episode.insurer} member {episode.policy_number}",
        "",
        *wrap(f"I am writing to let you know that {episode.patient} was {admitted} with {diagnosis}. "
              f"{first} {_lower_first(condition.course)}"),
        "",
        *wrap(f"{first} {went_home} after {_days(stay)} in hospital. The only new medicine is "
              f"{condition.medication}. I would be grateful if you could see {first} in your practice within "
              f"{rng.choice((5, 7, 10))} days."),
        "",
        "Yours sincerely,",
        "",
        f"Dr. {doctor['name']}",
        "Attending physician, Hospital Medicine",
        "",
        DISCLAIMER,
    ]
    fields = _fields(
        policy_number=episode.policy_number,
        patient_name=episode.patient,
        diagnosis=f"{condition.description} ({condition.code})",
        hospital_name=hospital["name"],
        hospital_address=hospital["address"],
        date_of_admission=episode.service_date.isoformat(),
        date_of_discharge=episode.discharge_date.isoformat(),
    )
    printed = {
        **fields,
        "diagnosis": diagnosis,
        "date_of_admission": long_date(episode.service_date),
        "date_of_discharge": long_date(episode.discharge_date),
    }
    return {"kind": "discharge_summary", "document_class": "discharge_summary", "template": "discharge_letter",
            "reference": encounter, "pages": [lines], "fields": fields, "printed": printed,
            "length_of_stay": stay, "stay_text": f"after {_days(stay)}",
            "admitted_text": admitted, "discharged_text": went_home}


# ---------------------------------------------------------------------------
# Policy documents
# ---------------------------------------------------------------------------
def _cost_sharing(rng: random.Random) -> dict[str, int]:
    deductible = rng.choice((750, 1250, 2000, 3000, 4000, 5500)) * 100
    return {
        "deductible": deductible,
        "out_of_pocket": deductible * 2 + rng.choice((0, 1000, 2500)) * 100,
        "coinsurance": rng.choice((10, 20, 25, 30)),
        "primary_care": rng.choice((15, 20, 25, 35)) * 100,
        "specialist": rng.choice((40, 50, 65, 80)) * 100,
        "emergency": rng.choice((150, 250, 300, 400)) * 100,
    }


def _coverage_period(rng: random.Random) -> tuple[date, date]:
    start = date(2026, rng.choice((1, 1, 1, 3, 7)), 1)
    return start, date(start.year + 1, start.month, 1) - timedelta(days=1)


def _coverage_certificate(episode: Episode, insurer: dict[str, str], rng: random.Random) -> dict[str, Any]:
    plan = f"{insurer['name'].split()[0]} {rng.choice(PLAN_TYPES)}"
    start, end = _coverage_period(rng)
    costs = _cost_sharing(rng)
    lines = [
        insurer["name"],
        f"{insurer['address']} | Member services {insurer['phone']}",
        "",
        "CERTIFICATE OF COVERAGE",
        f"Issued to {episode.patient}",
        f"Member ID {episode.policy_number} | Group no. {rng.randint(1000, 99999):06d}",
        f"Plan {plan}",
        f"Coverage effective {short_us(start)} through {short_us(end)}",
        "",
        "WHAT YOU PAY FOR IN-NETWORK CARE",
        f"Primary care office visit: {dollars(costs['primary_care'])} copay",
        f"Specialist office visit: {dollars(costs['specialist'])} copay",
        f"Emergency room visit: {dollars(costs['emergency'])} copay",
        f"Coinsurance (your share): {costs['coinsurance']}% once the deductible is met",
        f"Deductible: {dollars(costs['deductible'])} per calendar year",
        f"Out-of-pocket limit: {dollars(costs['out_of_pocket'])} per calendar year",
        "",
        *wrap("Covered care includes doctor visits, hospital care, surgery, emergency care, laboratory tests, imaging "
              "and prescription drugs. Care from providers outside the network is not covered except in an "
              "emergency."),
        *wrap("This certificate describes your coverage in brief. The group contract sets out the full terms, "
              "limits and exclusions, and it controls if the two differ."),
        "",
        DISCLAIMER,
    ]
    fields = _fields(policy_number=episode.policy_number, patient_name=episode.patient)
    return {"kind": "policy_summary", "document_class": "policy_document", "template": "coverage_certificate",
            "reference": episode.policy_number, "pages": [lines], "fields": fields, "printed": dict(fields),
            "costs": costs, "coverage_end": end, "end_text": f"through {short_us(end)}"}


def _plan_letter(episode: Episode, insurer: dict[str, str], rng: random.Random, fake: Faker) -> dict[str, Any]:
    plan = f"{insurer['name'].split()[0]} {rng.choice(PLAN_TYPES)}"
    start, end = _coverage_period(rng)
    costs = _cost_sharing(rng)
    written = start - timedelta(days=rng.randint(10, 25))
    lines = [
        insurer["name"],
        insurer["address"],
        "",
        long_date(written),
        "",
        episode.patient,
        f"Member ID {episode.policy_number}",
        "",
        f"Dear {episode.patient},",
        "",
        f"Welcome to {plan}",
        "",
        *wrap(f"Your {plan} policy with {insurer['name']} starts on {long_date(start)} and ends on {long_date(end)} "
              "unless it is renewed. This letter explains how you and the plan share the cost of covered care; the "
              "enclosed policy booklet has the full terms."),
        "",
        *wrap(f"Each calendar year you pay the first {dollars(costs['deductible'])} of covered costs yourself. This "
              f"is your deductible. After that you pay {costs['coinsurance']}% of the cost of covered care and we pay "
              f"the rest, until your payments for the year reach {dollars(costs['out_of_pocket'])}, your "
              "out-of-pocket limit. From then on we pay for covered care in full until the end of the calendar "
              "year."),
        "",
        *wrap(f"Some services have a fixed charge instead: {dollars(costs['primary_care'])} for a visit to your "
              f"primary care doctor, {dollars(costs['specialist'])} for a specialist and "
              f"{dollars(costs['emergency'])} for the emergency room."),
        "",
        *wrap("Preventive care, such as a yearly check-up and recommended vaccines, costs you nothing."),
        "",
        *wrap(f"Questions? Call member services on {insurer['phone']}."),
        "",
        "Sincerely,",
        "",
        f"{fake.first_name()} {fake.last_name()}",
        "Member Services",
        "",
        DISCLAIMER,
    ]
    fields = _fields(policy_number=episode.policy_number, patient_name=episode.patient)
    return {"kind": "policy_summary", "document_class": "policy_document", "template": "plan_letter",
            "reference": episode.policy_number, "pages": [lines], "fields": fields, "printed": dict(fields),
            "costs": costs, "coverage_end": end, "end_text": f"ends on {long_date(end)}"}


# ---------------------------------------------------------------------------
# Building the set
# ---------------------------------------------------------------------------
def _balanced(rng: random.Random, templates: tuple[str, str], count: int) -> list[str]:
    """count template names, half of each, in a seeded order."""
    names = [templates[position % 2] for position in range(count)]
    rng.shuffle(names)
    return names


def build_heldout(seed: int = HELDOUT_SEED) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (documents, questions) of the held-out set for the given seed."""
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    hospitals, insurers, physicians = _world(rng, fake)
    episodes = _episodes(rng, fake, hospitals, insurers, physicians)
    insurer_of = {insurer["name"]: insurer for insurer in insurers}

    invoice_templates = iter(_balanced(rng, ("itemized_statement", "billing_letter"), len(episodes)))
    report_templates = iter(_balanced(rng, ("soap_note", "consult_letter"), len(episodes) // 2))
    discharge_templates = iter(_balanced(rng, ("discharge_record", "discharge_letter"), len(episodes) // 2))
    accounts, references, visits, admissions, encounters = _Unique(), _Unique(), _Unique(), _Unique(), _Unique()
    drafts: list[tuple[Episode, dict[str, Any]]] = []
    for episode in episodes:
        if next(invoice_templates) == "itemized_statement":
            draft = _itemized_statement(episode, accounts.draw(lambda: str(rng.randint(30000000, 99999999))), rng)
        else:
            reference = references.draw(lambda: f"HB/2026/{rng.randint(1000, 99999):05d}")
            draft = _billing_letter(episode, reference, rng, fake)
        drafts.append((episode, draft))
        if episode.discharge_date is None:
            if next(report_templates) == "soap_note":
                draft = _soap_note(episode, visits.draw(lambda: f"V{rng.randint(10000000, 99999999)}"), rng)
            else:
                reference = references.draw(lambda: f"OPD/26/{rng.randint(1000, 9999)}")
                draft = _consult_letter(episode, reference, rng, fake)
        elif next(discharge_templates) == "discharge_record":
            draft = _discharge_record(episode, admissions.draw(lambda: f"IP-26-{rng.randint(1000, 99999):05d}"), rng)
        else:
            draft = _discharge_letter(episode, encounters.draw(lambda: str(rng.randint(2000000, 9999999))), rng, fake)
        drafts.append((episode, draft))
    policy_templates = iter(_balanced(rng, ("coverage_certificate", "plan_letter"), len(episodes) // 2))
    for episode in rng.sample(episodes, len(episodes) // 2):
        insurer = insurer_of[episode.insurer]
        if next(policy_templates) == "coverage_certificate":
            draft = _coverage_certificate(episode, insurer, rng)
        else:
            draft = _plan_letter(episode, insurer, rng, fake)
        drafts.append((episode, draft))

    rng.shuffle(drafts)  # ids and filenames carry no hint of the document type
    documents, extras = [], {}
    for position, (episode, draft) in enumerate(drafts, start=1):
        doc_id = f"ho-{position:03d}"
        pages = ["\n".join(_page(lines)) for lines in draft.pop("pages")]
        extras[doc_id] = (episode, {key: draft.pop(key) for key in list(draft) if key not in (
            "kind", "document_class", "template", "reference", "fields", "printed")})
        documents.append({"id": doc_id, "filename": f"{doc_id}.pdf", **draft, "patient": episode.patient,
                          "pages": pages})
    return documents, _questions(documents, extras, rng)


# ---------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------
def _money(cents: int) -> str:
    return f"{cents / 100:.2f}"


def _invoice_questions(doc, episode: Episode, paraphrase: bool) -> list[dict[str, Any]]:
    ref, who, total = doc["reference"], doc["patient"], _money(episode.total_cents)
    shown, hospital = money(episode.total_cents), episode.hospital["name"]
    if doc["template"] == "itemized_statement":
        questions = [
            _question(doc, f"How much was charged in total on account {ref}?", total, "money", shown, "identifier"),
            _question(doc, f"Which hospital holds account {ref}?", hospital, "text", hospital, "identifier"),
            _question(doc, f"What total charges appear on {who}'s itemized statement?", total, "money", shown,
                      "descriptive"),
        ]
    else:
        questions = [
            _question(doc, f"What total does the letter with reference {ref} give for the charges?", total, "money",
                      shown, "identifier"),
            _question(doc, f"Which hospital sent the letter with reference {ref}?", hospital, "text", hospital,
                      "identifier"),
            _question(doc, f"What do the charges in {who}'s billing letter come to?", total, "money", shown,
                      "descriptive"),
        ]
    if paraphrase:
        questions.append(_question(doc, f"How much did {who}'s care cost in all?", total, "money", shown,
                                   "paraphrase"))
    return questions


def _report_questions(doc, episode: Episode, extra: dict[str, Any]) -> list[dict[str, Any]]:
    ref, who, doctor, pressure = doc["reference"], doc["patient"], episode.physician["name"], extra["blood_pressure"]
    if doc["template"] == "soap_note":
        identifier = _question(doc, f"Which clinician saw the patient on visit {ref}?", doctor, "text", doctor,
                               "identifier")
        descriptive = _question(doc, f"What BP does the objective section of {who}'s visit note record?", pressure,
                                "text", pressure, "descriptive")
    else:
        identifier = _question(doc, f"Who signed the letter with reference {ref}?", doctor, "text", doctor,
                               "identifier")
        descriptive = _question(doc, f"What blood pressure does {who}'s consultation letter give?", pressure, "text",
                                pressure, "descriptive")
    paraphrase = _question(doc, f"What were {who}'s systolic and diastolic readings at the appointment?", pressure,
                           "text", pressure, "paraphrase")
    return [identifier, descriptive, paraphrase]


def _discharge_questions(doc, episode: Episode, extra: dict[str, Any]) -> list[dict[str, Any]]:
    ref, who, stay = doc["reference"], doc["patient"], str(extra["length_of_stay"])
    admitted, discharged = episode.service_date.isoformat(), episode.discharge_date.isoformat()
    medication = episode.condition.medication.split(" ")[0]
    if doc["template"] == "discharge_record":
        questions = [
            _question(doc, f"When did the patient on admission {ref} leave the hospital?", discharged, "date",
                      extra["discharged_text"], "identifier"),
            _question(doc, f"How long was {who}'s hospitalization according to the discharge record?", stay,
                      "number", extra["stay_text"], "descriptive"),
            _question(doc, f"What admission date does {who}'s discharge record give?", admitted, "date",
                      extra["admitted_text"], "descriptive"),
        ]
    else:
        questions = [
            _question(doc, f"When did the patient on encounter {ref} leave the hospital?", discharged, "date",
                      extra["discharged_text"], "identifier"),
            _question(doc, f"How many days in hospital does {who}'s discharge letter mention?", stay, "number",
                      extra["stay_text"], "descriptive"),
            _question(doc, f"On what date does {who}'s discharge letter say the admission began?", admitted, "date",
                      extra["admitted_text"], "descriptive"),
        ]
    questions.append(_question(doc, f"Which drug did {who} leave the hospital with?", medication, "text", medication,
                               "paraphrase"))
    return questions


def _policy_questions(doc, extra: dict[str, Any]) -> list[dict[str, Any]]:
    ref, who, costs = doc["reference"], doc["patient"], extra["costs"]
    deductible, limit = costs["deductible"], costs["out_of_pocket"]
    letter = "certificate of coverage state" if doc["template"] == "coverage_certificate" else "plan letter give"
    return [
        _question(doc, f"How large is the deductible for member ID {ref}?", _money(deductible), "money",
                  dollars(deductible), "identifier"),
        _question(doc, f"On what date does member {ref}'s coverage stop?", extra["coverage_end"].isoformat(), "date",
                  extra["end_text"], "identifier"),
        _question(doc, f"What out-of-pocket limit does {who}'s {letter}?", _money(limit), "money", dollars(limit),
                  "descriptive"),
        _question(doc, f"What is the highest amount {who} would have to pay for their own care in a single year?",
                  _money(limit), "money", dollars(limit), "paraphrase"),
    ]


UNANSWERABLE_PER_KIND = {"invoice": 2, "medical_report": 1, "discharge_summary": 2, "policy_summary": 1}


def _questions(documents: list[dict[str, Any]], extras: dict, rng: random.Random) -> list[dict[str, Any]]:
    questions = []
    unanswerable = dict.fromkeys(UNANSWERABLE_PER_KIND, 0)
    paraphrased_invoices = 0
    for doc in documents:
        episode, extra = extras[doc["id"]]
        kind = doc["kind"]
        if kind == "invoice":
            questions += _invoice_questions(doc, episode, paraphrase=paraphrased_invoices < 6)
            paraphrased_invoices += 1
        elif kind == "medical_report":
            questions += _report_questions(doc, episode, extra)
        elif kind == "discharge_summary":
            questions += _discharge_questions(doc, episode, extra)
        else:
            questions += _policy_questions(doc, extra)
        if unanswerable[kind] < UNANSWERABLE_PER_KIND[kind]:
            unanswerable[kind] += 1
            wording, _ = UNANSWERABLE[doc["template"]]
            questions.append(_question(doc, wording.format(ref=doc["reference"]), None, "none", None, "identifier"))
    rng.shuffle(questions)
    for number, question in enumerate(questions, start=1):
        question["id"] = f"hq-{number:03d}"
    return [{"id": q.pop("id"), **q} for q in questions]
