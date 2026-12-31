def expand_runs(s):
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        i += 1
        start = i
        while i < len(s) and s[i].isdigit():
            i += 1
        count = int(s[start:i]) if i > start else 1
        out.append(ch * count)
    return "".join(out)
