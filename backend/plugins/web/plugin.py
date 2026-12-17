"""
web/plugin.py  —  Scarlett Web Agent Plugin
==============================================
Replaces the old Gemini Computer Use (screenshot pixel-clicking) approach
with browser-use 1.0 + Gemma 4 (via Google AI Studio free tier).

How it works:
- browser-use drives a real Chromium via Playwright, reads the DOM tree
  (not pixels), and calls the LLM with structured actions.
- Gemma 4 32B on Google AI Studio: 14,400 req/day free, native function
  calling baked into the architecture.
- Screenshots are captured from the browser after each step and streamed
  to the Scarlett frontend (BrowserWindow.jsx) via ctx.emit().
- Human-in-the-Loop: when the agent reaches a sensitive point (e.g. payment
  confirmation), it pauses and waits for the user to approve via the
  frontend input bar before continuing.

Dependencies (add to plugin.json):
  pip: ["browser-use", "python-dotenv"]
  playwright: run `playwright install chromium` after pip install

Environment variables (.env):
  GOOGLE_API_KEY=your_key_from_aistudio.google.com
"""

import asyncio
import base64
import os
from dotenv import load_dotenv
from playwright.async_api import async_playwright

# browser-use 1.0 imports
from browser_use import Agent, Browser
from browser_use.llm import ChatGoogle

import contextlib


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

load_dotenv()

# Gemma 4 32B: best free-tier option on AI Studio (14,400 req/day)
# Fallback: "gemma-4-27b-it" (same quota, slightly smaller)
MODEL_ID = "gemini-3.1-flash-lite"

SCREEN_WIDTH  = 1440
SCREEN_HEIGHT = 900

# How often (in seconds) to poll the browser for a new screenshot while
# the agent is running. Lower = smoother UI, but more CPU.
SCREENSHOT_POLL_INTERVAL = 1.5

# Phrases in the agent's task output that signal a Human-in-the-Loop pause.
# If any of these appear in the LLM's reasoning, the agent will stop and
# wait for user confirmation before proceeding.
HITL_TRIGGERS = [
    "payment",
    "confirm order",
    "place order",
    "checkout",
    "pay now",
    "submit",
    "purchase",
]

def _browser_env() -> dict:
    """Environment for the Chromium subprocess, minus LD_PRELOAD (proxychains4's
    hook breaks Chromium's sandboxed zygote clone()/socket() calls)."""
    env = dict(os.environ)
    env.pop("LD_PRELOAD", None)
    return env

@contextlib.contextmanager
def _without_ld_preload():
    """Temporarily hide LD_PRELOAD from this process's env for the duration
    of a Chromium (sub)process launch, so proxychains4's libproxychains4.so
    hook doesn't break Chromium's sandboxed zygote. Restored right after -
    this process's own network calls (ChatGoogle, Gemini Live) are already
    hooked for their whole lifetime regardless of this, since LD_PRELOAD is
    only consulted when a process is exec'd, not on every syscall."""
    original = os.environ.pop("LD_PRELOAD", None)
    try:
        yield
    finally:
        if original is not None:
            os.environ["LD_PRELOAD"] = original

# ---------------------------------------------------------------------------
# WebAgent  —  wraps browser-use Agent for Scarlett
# ---------------------------------------------------------------------------

class WebAgent:
    """
    Scarlett's browser automation agent.

    Usage:
        agent = WebAgent()
        result = await agent.run_task(
            prompt="Go to Snapp Food and add a Margherita pizza to cart.",
            update_callback=my_callback,
            hitl_callback=my_hitl_callback,
        )
    """

    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise ValueError(
                "GOOGLE_API_KEY is not set. "
                "Get a free key from https://aistudio.google.com/apikey"
            )

        # ChatGoogle uses Google AI Studio / Gemini API under the hood.
        # Gemma 4 models are available on AI Studio with the same key.
        self.llm = ChatGoogle(model=MODEL_ID)

        # Persistent browser: keep_alive=True lets us reuse the browser
        # across multiple tasks without relaunching Chromium every time.
        with _without_ld_preload():
            self.browser = Browser(
                kind="chromium",
                headless=True,
                keep_alive=True,
            )

        # Asyncio event used for Human-in-the-Loop pausing.
        # When the agent needs confirmation, it sets self._hitl_event and
        # awaits it. The frontend sends a message that calls resume_hitl().
        self._hitl_event: asyncio.Event | None = None
        self._hitl_approved: bool = False

        # Reference to the running playwright page (for screenshots).
        self._page = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def _test_google_browser(self):
        print("[WEB TEST] Starting independent browser test...")

        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(
                    channel="chrome",
                    headless=True,
                    env=_browser_env(),
                )

                page = await browser.new_page()

                response = await page.goto(
                    "https://www.google.com",
                    wait_until="domcontentloaded",
                    timeout=30000
                )

                print(f"[WEB TEST] Google URL: {page.url}")
                print(f"[WEB TEST] Google Title: {await page.title()}")
                print(
                    f"[WEB TEST] HTTP Status: "
                    f"{response.status if response else 'Unknown'}"
                )

                await browser.close()

                print("[WEB TEST] Browser test completed successfully.")

        except Exception as e:
            print(f"[WEB TEST ERROR] {type(e).__name__}: {e}")

    async def run_task(
        self,
        prompt: str,
        update_callback=None,
        hitl_callback=None,
    ) -> str:
        """
        Run a browser task.

        Args:
            prompt:          Natural-language instruction for the agent.
            update_callback: async (image_b64: str | None, log: str) -> None
                             Called after each step with a base64 PNG screenshot
                             and a log line. image_b64 is None if screenshot fails.
            hitl_callback:   async (message: str) -> None
                             Called when the agent reaches a sensitive action
                             and needs human confirmation. The UI should show
                             the message and an Approve / Cancel button, then
                             call agent.resume_hitl(approved=True/False).

        Returns:
            The agent's final answer string, or an error message.
        """
        print(f"[WEB] Task started: {prompt!r}")

        # Reset HITL state for this run
        self._hitl_event   = None
        self._hitl_approved = False

        # Build the browser-use Agent for this task.
        # A new Agent per task is fine; the Browser is reused via keep_alive.
        agent = Agent(
            task=prompt,
            llm=self.llm,
            browser=self.browser,
            # Disable the built-in judge to save API requests on free tier.
            judge=False,
            # Extend the system message so the agent knows it should pause
            # before any financial/irreversible action.
            extend_system_message=(
                "IMPORTANT: Before completing any purchase, payment, order "
                "submission, or other irreversible action, you MUST stop and "
                "output the exact phrase 'AWAITING_HUMAN_CONFIRMATION' followed "
                "by a summary of what you are about to do. Wait for further "
                "instructions before proceeding."
            ),
        )

        # Start the screenshot polling loop in the background.
        poll_task = asyncio.create_task(
            self._screenshot_loop(update_callback)
        )

        try:

            browser_test_task = asyncio.create_task(
                self._test_google_browser()
            )

            # Run the agent (blocks until done or max_steps reached).
            with _without_ld_preload():
                result = await agent.run(
                    max_steps=30,
                    timeout=600,
                )
            await browser_test_task

            final_text = result.final_result() or "(agent finished without a summary)"
            print(f"[WEB] Task finished: {final_text[:200]}")

            # Check if the agent stopped for HITL confirmation
            if "AWAITING_HUMAN_CONFIRMATION" in final_text:
                approved = await self._do_hitl(final_text, hitl_callback)
                if not approved:
                    return "Task cancelled by user."

                # Resume: run the agent again with a continuation prompt
                continuation_agent = Agent(
                    task=f"{prompt}\n\nThe user has confirmed. Please proceed.",
                    llm=self.llm,
                    browser=self.browser,
                    judge=False,
                )
                with _without_ld_preload():
                    result2 = await continuation_agent.run(max_steps=15, timeout=300)
                    
                final_text = result2.final_result() or "(no summary after confirmation)"

            return final_text

        except Exception as e:
            err = f"Agent error: {e}"
            print(f"[WEB] {err}")
            if update_callback:
                await update_callback(None, err)
            return err

        finally:
            poll_task.cancel()
            # Take one last screenshot so the UI shows the final state.
            if update_callback:
                img = await self._take_screenshot()
                if img:
                    await update_callback(img, "Task complete.")

    def resume_hitl(self, approved: bool) -> None:
        """
        Called by the frontend when the user clicks Approve or Cancel.
        Unblocks the HITL wait in run_task().
        """
        self._hitl_approved = approved
        if self._hitl_event:
            self._hitl_event.set()

    async def close(self) -> None:
        """Shut down the persistent browser."""
        await self.browser.close()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _take_screenshot(self) -> str | None:
        """
        Capture the current browser page as base64-encoded JPEG.
        Returns None if the browser isn't running yet.
        """
        try:
            # Browser._screenshot() in browser-use 1.0 only takes `timeout`.
            jpeg_bytes = await asyncio.to_thread(self.browser._screenshot, 5.0)
            if jpeg_bytes:
                return base64.b64encode(jpeg_bytes).decode("utf-8")
        except Exception as e:
            print(f"[WEB] screenshot failed: {e}")
        return None

    async def _screenshot_loop(self, update_callback) -> None:
        """
        Background task: takes a screenshot every SCREENSHOT_POLL_INTERVAL
        seconds and sends it to the frontend via update_callback.
        """
        if not update_callback:
            return
        while True:
            await asyncio.sleep(SCREENSHOT_POLL_INTERVAL)
            img = await self._take_screenshot()
            if img:
                await update_callback(img, "")   # empty log = screenshot only

    async def _do_hitl(
        self,
        agent_message: str,
        hitl_callback,
    ) -> bool:
        """
        Pause execution and wait for human confirmation.
        Returns True if approved, False if cancelled.
        """
        self._hitl_event   = asyncio.Event()
        self._hitl_approved = False

        # Notify the frontend
        summary = agent_message.split("AWAITING_HUMAN_CONFIRMATION")[-1].strip()
        display = f"⚠️ Agent is waiting for your approval:\n\n{summary}"
        print(f"[WEB] HITL pause: {summary[:200]}")

        if hitl_callback:
            await hitl_callback(display)

        # Wait (up to 5 minutes) for the user to respond
        try:
            await asyncio.wait_for(self._hitl_event.wait(), timeout=300)
        except asyncio.TimeoutError:
            print("[WEB] HITL timed out — cancelling task")
            return False

        return self._hitl_approved