def expand_runs(s):
    parts = []
    letter = None
    digits = ""
    for ch in s:
        if ch.isalpha():
            if letter is not None:
                parts.append(letter * (int(digits) if digits else 1))
            letter, digits = ch, ""
        else:
            digits += ch
    if letter is not None:
        parts.append(letter * (int(digits) if digits else 1))
    return "".join(parts)
