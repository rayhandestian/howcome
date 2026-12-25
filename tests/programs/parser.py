def parse(tokens):
    def expr():
        v = term()
        while tokens and tokens[0] in "+-":
            v = v + term() if tokens.pop(0) == "+" else v - term()
        return v
    def term():
        v = atom()
        while tokens and tokens[0] in "*/":
            v = v * atom() if tokens.pop(0) == "*" else v / atom()
        return v
    def atom():
        t = tokens.pop(0)
        if t == "(":
            v = expr()
            tokens.pop(0)
            return v
        return float(t)
    return expr()
print(parse("2 * ( 3 + 4 ) - 10 / 4".split()))
