"""The research page's shared data cache, run in Streamlit's own test runner."""
import re

from streamlit.testing.v1 import AppTest


def _two_fetches():
    # Runs as a Streamlit script: two visitors fetch the same coin within the cache time
    from unittest import mock

    import streamlit as st

    from dashboards.views import research

    def fake_fetch(token, log_fn=None):
        log_fn("Reading the market data...")
        return {"token": token, "data_summary": {}, "risk_checks": []}

    st.cache_data.clear()
    with mock.patch.object(research, "fetch_and_analyse", fake_fetch), \
            mock.patch.object(research, "count_search", lambda *a, **k: None):
        research._fetch("EXM")
        st.session_state.pop("analysis")
        research._fetch("EXM")


def test_a_repeat_fetch_is_served_from_the_cache():
    # A cache hit replayed the progress lines into a box made outside the cached
    # function, which Streamlit refuses: the second visitor got an error instead of data
    at = AppTest.from_function(_two_fetches).run(timeout=30)
    assert not at.exception
    assert not at.error, [e.value for e in at.error]
    assert at.session_state["analysis"]["token"] == "EXM"
    assert [s.label for s in at.status] == ["Data for EXM is ready"] * 2


def _monitor_fetch():
    from unittest import mock

    import streamlit as st

    from dashboards.views import research

    st.session_state["counted"] = []
    fake = mock.MagicMock(headers={"User-Agent": "Mozilla/5.0 HeadlessChrome BRP-monitor"})
    with mock.patch.object(research, "fetch_and_analyse",
                           lambda token, log_fn=None: {"token": token, "data_summary": {}, "risk_checks": []}), \
            mock.patch.object(research.st, "context", fake), \
            mock.patch.object(research, "count_search", lambda *a, **k: st.session_state["counted"].append(a)):
        research._fetch("EXN")


def test_the_monitor_is_not_counted_as_a_search():
    at = AppTest.from_function(_monitor_fetch).run(timeout=30)
    assert not at.exception
    assert at.session_state["counted"] == []


def _research_page():
    from unittest import mock

    import streamlit as st

    from dashboards.views import research

    def fake_fetch(token, log_fn=None):
        if st.session_state.get("fail"):
            raise RuntimeError("The data providers did not answer.")
        return {"token": token, "data_summary": {}, "risk_checks": []}

    st.cache_data.clear()
    with mock.patch.object(research, "choose_chain", lambda *a, **k: "EXS"), \
            mock.patch.object(research, "fetch_and_analyse", fake_fetch), \
            mock.patch.object(research, "count_search", lambda *a, **k: None):
        research.render()


def _walk(node):
    yield node
    for child in getattr(node, "children", {}).values():
        yield from _walk(child)


def test_a_fetch_scrolls_to_the_progress_and_then_to_the_results():
    # On a phone the two cards stack, so the progress and the results appear below the
    # screen and the visitor saw nothing happen after tapping the button
    at = AppTest.from_function(_research_page).run(timeout=30)
    at.button(key="fetch_free").click().run(timeout=30)
    assert not at.exception
    names = _blocks_of(at)
    assert names[:2] == ["progress", "progress box"]
    assert "results" in names
    # The next click on anything else does not scroll the page again
    at.run(timeout=30)
    assert not [n for n in _blocks_of(at) if n in ("progress", "results")]


def test_a_failed_fetch_does_not_scroll_to_results():
    at = AppTest.from_function(_research_page)
    at.session_state["fail"] = True
    at.run(timeout=30)
    at.button(key="fetch_free").click().run(timeout=30)
    assert "results" not in _blocks_of(at)
    assert at.error


def _blocks_of(at):
    """The page in order: each scroll spot by name, and the progress box."""
    out = []
    for node in _walk(at._tree):
        if getattr(node, "type", None) == "html" and "brp-scroll-spot" in node.proto.body:
            out.append(re.search(r'id="brp-at-([a-z-]+)-[0-9a-f]{8}"', node.proto.body).group(1))
        elif type(node).__name__ == "Status":
            out.append("progress box")
    return out
