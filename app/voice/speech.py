"""Turn stored values into text a voice can read aloud clearly."""

from datetime import datetime

from ..validation import DATE_FORMAT, US_STATES

# Letters that are easily mistaken for each other over the phone.
SOUND_ALIKES = {
    "B": "Boy", "D": "David", "P": "Peter", "T": "Tom", "V": "Victor", "M": "Mary", "N": "Nancy",
}  # fmt: skip


def build_read_back(draft: dict) -> str:
    """Everything on file, in the order a person would confirm it."""
    address = ", ".join(
        part
        for part in (
            draft["address_line_1"],
            draft.get("address_line_2"),
            draft["city"],
            US_STATES[draft["state"]],
            spaced(draft["zip_code"].replace("-", " dash ")),
        )
        if part
    )
    lines = [
        f"Name: {draft['first_name']} {draft['last_name']}, "
        f"last name spelled {spelled(draft['last_name'])}",
        f"Date of birth: {spoken_date(draft['date_of_birth'])}",
        f"Sex: {draft['sex']}",
        f"Phone: {spoken_phone(draft['phone_number'])}",
        f"Address: {address}",
    ]
    optional = (
        ("Email", "email", spoken_email),
        ("Insurance", "insurance_provider", str),
        ("Member ID", "insurance_member_id", spaced),
        ("Preferred language", "preferred_language", str),
        ("Emergency contact", "emergency_contact_name", str),
        ("Emergency contact phone", "emergency_contact_phone", spoken_phone),
    )
    lines += [f"{label}: {speak(draft[name])}" for label, name, speak in optional if draft.get(name)]
    return ". ".join(lines) + "."


def spoken_date(value: str) -> str:
    parsed = datetime.strptime(value, DATE_FORMAT)
    return f"{parsed:%B} {parsed.day}, {parsed.year}"


def spoken_phone(digits: str) -> str:
    return ", ".join(spaced(group) for group in (digits[:3], digits[3:6], digits[6:]))


def spoken_email(email: str) -> str:
    return email.replace("@", " at ").replace(".", " dot ")


def spaced(value: str) -> str:
    """'94107' -> '9 4 1 0 7', leaving whole words such as 'dash' alone."""
    return " ".join(word if word == "dash" else " ".join(word) for word in value.split())


def spelled(name: str) -> str:
    """'Sajid' -> 'S, A, J, I, D as in David', so the caller can hear a wrong letter."""
    symbols = {"-": "hyphen", "'": "apostrophe"}

    def say(ch: str) -> str:
        letter = symbols.get(ch, ch.upper())
        return f"{letter} as in {SOUND_ALIKES[letter]}" if letter in SOUND_ALIKES else letter

    return ", ".join(say(ch) for ch in name)
