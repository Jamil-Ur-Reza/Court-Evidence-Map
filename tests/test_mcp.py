import asyncio

from mcp import Client

from sem.mcp.server import mcp

DOCKET = "22-7466"


def run(coro):
    return asyncio.run(coro)


def test_tools_listed():
    async def go():
        async with Client(mcp) as c:
            return {t.name for t in (await c.list_tools()).tools}

    assert run(go()) >= {
        "list_cases",
        "get_case_map",
        "get_speaker_positions",
        "ask_with_citations",
    }


def test_get_case_map_and_speaker():
    async def go():
        async with Client(mcp) as c:
            m = await c.call_tool("get_case_map", {"docket": DOCKET})
            s = await c.call_tool("get_speaker_positions", {"docket": DOCKET, "speaker": "Thomas"})
            bad = await c.call_tool("get_case_map", {"docket": "99-999"})
            return m, s, bad

    m, s, bad = run(go())
    assert not m.is_error and m.structured_content["case_name"] == "Glossip v. Oklahoma"
    assert s.structured_content["speaker"] == "Clarence Thomas"
    assert s.structured_content["claims"][0]["quote"]
    assert bad.is_error and "unknown docket '99-999'" in bad.content[0].text
