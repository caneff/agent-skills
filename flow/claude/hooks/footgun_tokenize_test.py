from footgun_tokenize import tokenize


def words(cmd, nested=None, ticks=None):
    toks = tokenize(cmd, [] if nested is None else nested, ticks)
    return [t for k, t in toks if k == "w"]


def test_ansi_c_escaped_quote_stays_in_one_word():
    got = words("echo $'it\\'s'; pkill -f foo")
    assert got == ["echo", "it's", "pkill", "-f", "foo"]


def test_ansi_c_quote_reads_escapes():
    assert words("echo $'a\\nb'") == ["echo", "a\nb"]


def test_ansi_c_paren_inside_command_substitution():
    nested = []
    words("echo $(printf $'\\')'); ls", nested)
    assert nested == ["printf $'\\')'"]


def test_dollar_paren_word_keeps_its_own_start():
    cmd = "gh pr view -R$(echo o/r) 1"
    w = [t for k, t in tokenize(cmd, []) if k == "w"][3]
    assert cmd[slice(*w.span)] == "-R$(echo o/r)"


def test_double_quoted_backtick_body_reaches_nested():
    nested, ticks = [], []
    words('echo "`git status`"', nested, ticks)
    assert nested == ["git status"]
    assert ticks == ["git status"]


def test_ansi_c_hex_and_octal_escapes_are_read():
    assert words("$'\\x67it' $'\\147it'") == ["git", "git"]


def test_dollar_dollar_before_a_quote_is_not_ansi_c():
    got = words("echo $$'a\\' ; pkill -f foo #'")
    assert got[:2] == ["echo", "$$a\\"]
    assert "pkill" in got


def test_a_backslash_newline_inside_double_quotes_is_removed():
    # bash joins the lines, so this is the one word `-c`.
    words = [t for k, t in tokenize('bash "\\\n-c" x', []) if k == "w"]
    assert words == ["bash", "-c", "x"]
