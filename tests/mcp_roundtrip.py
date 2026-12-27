"""Talk to the ONE MEMORY MCP server over stdio exactly like an agent would.

Usage: python tests/mcp_roundtrip.py
Uses a throwaway home/data dir so real configs and memory are untouched.
"""

import asyncio
import os
import shutil
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    tmp = tempfile.mkdtemp(prefix="onememory-rt-")
    try:
        env = dict(os.environ, ONEMEMORY_HOME=tmp, ONEMEMORY_DIR=tmp, ONEMEMORY_EMBEDDER="hash")
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "onememory", "serve"], env=env
        )
        project = os.path.join(tmp, "cricket-app")
        os.makedirs(project)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = sorted(t.name for t in (await session.list_tools()).tools)
                print("tools:", tools)
                expected = [
                    "answer_question",
                    "forget_memory",
                    "get_context",
                    "get_raw",
                    "link_topic",
                    "list_topics",
                    "rename_topic",
                    "save_memory",
                    "search_memory",
                ]
                assert tools == expected, f"unexpected tools: {tools}"

                async def call(name, **args):
                    res = await session.call_tool(name, args)
                    text = "\n".join(c.text for c in res.content if hasattr(c, "text"))
                    print(f"\n>>> {name}({args})\n{text}")
                    return text

                ctx = await call("get_context", cwd=project, hint="cricket batting stats")
                assert "cricket-app" in ctx
                await call("save_memory", cwd=project, kind="goal", text="Batting stats app for club cricket")
                out = await call("save_memory", cwd=project, kind="next", text="Add strike-rate chart")
                next_id = int(out.split("#")[1].split()[0])
                await call("save_memory", cwd=project, kind="done", text="Strike-rate chart added", replaces_id=next_id)
                temp = await call("save_memory", cwd=project, kind="note", text="Temporary wrong note")
                temp_id = int(temp.split("#")[1].split()[0])
                forgot = await call("forget_memory", fact_id=temp_id)
                assert "Archived" in forgot

                ctx2 = await call("get_context", cwd=project)
                assert "Batting stats app" in ctx2 and "Strike-rate chart added" in ctx2
                assert "Temporary wrong note" not in ctx2

                hits = await call("search_memory", query="strike rate", cwd=project)
                assert "Strike-rate chart added" in hits
                topics = await call("list_topics")
                assert "cricket-app" in topics
                print("\nMCP roundtrip PASSED.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
