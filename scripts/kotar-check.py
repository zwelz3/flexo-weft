#!/usr/bin/env python3
"""Open a mirrored Flexo commit in Kotar, headless, through a ``sysmlv2.flexo.connections`` entry.

What it does, in a Chromium profile of its own:

1. opens Kotar (a static build served on ``--kotar``, for example the workbench's Kotar
   origin or ``python -m workbench.kotar --port 9090``);
2. adds the connection ``--name`` of kind ``sysmlv2`` at ``--connection`` (the stack's
   CORS front, ``http://127.0.0.1:9084/sysmlv2``) through Manage Flexo Connections, and
   makes it active;
3. opens the project, selects the head commit of ``--branch`` in the History tab and
   runs Inspect elements, which reads ``GET .../commits/{id}/elements``;
4. prints the requests Kotar made to the connection and what the snapshot view reports,
   and writes screenshots under ``--out``.

Kotar shows its end user license agreement on first start. This script does not accept
it unless ``--accept-eula`` is given: the person who runs it accepts the agreement, once,
for the profile in ``--profile``. Requires Playwright (``~/.cache/wb-test-venv``).

    kotar-check.py --project weft-weft --branch main
"""

from __future__ import annotations

import argparse
import urllib.request
import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright


async def run(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    seen: list[str] = []
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            args.profile, headless=True, viewport={"width": 1600, "height": 1000}
        )
        host = args.connection.split("/")[2]
        ctx.on("request", lambda r: seen.append(f"{r.method} {r.url} accept={r.headers.get('accept')}") if host in r.url else None)
        ctx.on("response", lambda r: seen.append(f"  -> {r.status} {r.headers.get('content-type')}") if host in r.url else None)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(args.kotar)
        await page.wait_for_timeout(12000)
        if await page.get_by_text("I have read and agree", exact=False).count():
            if not args.accept_eula:
                print("Kotar shows its license agreement; accept it in this profile first, or pass --accept-eula", file=sys.stderr)
                await ctx.close()
                return 2
            await page.locator("input[type=checkbox]").first.check()
            await page.get_by_role("button", name="I Agree").click()
            await page.wait_for_timeout(3000)

        async def command(name: str) -> None:
            await page.keyboard.press("F1")
            await page.wait_for_timeout(500)
            await page.keyboard.type(name, delay=10)
            await page.wait_for_timeout(700)
            await page.keyboard.press("Enter")
            await page.wait_for_timeout(1500)

        panel = page.locator(".sysmlv2-flexo").first
        await command("Manage Flexo Connections")
        try:
            await page.locator(".part.panel [aria-label*='Maximize']").first.click(timeout=3000)
        except Exception:
            pass
        rows = await page.locator(".flx-mng-rowname").all_inner_texts()
        if not any(args.name in r for r in rows):
            await page.get_by_text("+ Add connection").first.click()
            await page.wait_for_timeout(1000)
            await page.locator('input[placeholder^="Display name"]').fill(args.name)
            await page.locator('input[placeholder^="http(s)"]').fill(args.connection)
            await page.get_by_role("button", name="Test connection", exact=True).click()
            await page.wait_for_timeout(4000)
            await page.get_by_role("button", name="Add connection", exact=True).click()
            await page.wait_for_timeout(2000)
        await page.get_by_text(args.name).first.click()
        await page.wait_for_timeout(1000)
        test = page.get_by_role("button", name="Test connection", exact=True)
        if await test.count():
            await test.click()
            await page.wait_for_timeout(4000)
        report: dict[str, object] = {"connection_form": (await panel.inner_text())[-400:]}
        active = page.get_by_role("button", name="Set active", exact=True)
        if await active.count():
            await active.click()
            await page.wait_for_timeout(1500)
        await page.locator("button[title='Back to explorer']").first.click()
        await page.wait_for_timeout(4000)
        await panel.get_by_text(args.project).first.click()
        await page.wait_for_timeout(8000)
        await page.screenshot(path=str(out / "kotar-history.png"))
        report["history"] = (await panel.inner_text())[:1500]
        # The History tab labels a branch with its name, and flexo-sysmlv2 names every
        # default branch "Initial", so find the head's row by the commit id Kotar shows.
        with urllib.request.urlopen(f"{args.connection}/projects/{args.project}/branches/{args.branch}", timeout=120) as r:
            head_id = json.load(r)["head"]["@id"]
        report["head"] = head_id
        await panel.get_by_text(head_id[:8], exact=True).first.click()
        await page.wait_for_timeout(5000)
        inspect = page.get_by_role("button", name="Inspect elements…")
        if await inspect.count():
            await inspect.click()
            for _ in range(int(args.wait / 5)):
                await page.wait_for_timeout(5000)
                if await page.get_by_text("full snapshot", exact=False).count():
                    break
            await page.wait_for_timeout(2000)
            await page.screenshot(path=str(out / "kotar-snapshot.png"))
            body = await page.evaluate("document.body.innerText")
            start = body.find("PAYLOAD")
            report["snapshot"] = body[start:start + 600] if start >= 0 else body[:600]
        report["requests"] = seen
        print(json.dumps(report, indent=2))
        await ctx.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kotar", default="http://127.0.0.1:9090/")
    parser.add_argument("--connection", default="http://127.0.0.1:9084/sysmlv2")
    parser.add_argument("--name", default="Local Flexo (flexo-weft)")
    parser.add_argument("--project", required=True)
    parser.add_argument("--branch", default="main")
    parser.add_argument("--profile", default=str(Path(__file__).resolve().parent.parent / "state" / "kotar-profile"))
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "state" / "kotar-check"))
    parser.add_argument("--wait", type=int, default=600, help="seconds to wait for the snapshot")
    parser.add_argument("--accept-eula", action="store_true", help="accept Kotar's license agreement in the profile")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
