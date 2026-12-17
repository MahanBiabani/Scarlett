# Web Plugin

## Tools

### `run_web_agent`
Launches a real browser and completes a task on the web autonomously.

**When to use:**
- User wants something searched, fetched, navigated, filled out, or submitted on a website.
- User wants to place an order, book something, or interact with a web app.
- Prefer direct navigation when the target URL is already known — don't browse unnecessarily.
- Streams a live browser view to the UI while working — don't narrate every intermediate step.

**How to call:**
Give the agent a detailed, specific prompt. Include the target site, what to find, and the end goal.
Bad:  `"order food"`
Good: `"Go to snappfood.ir, search for Margherita pizza, add the first result to the cart, and go to the checkout page. Stop before payment."`

---

### `approve_web_action`
Resumes the web agent after it has paused for human confirmation.

**When to use:**
- The web agent has stopped and is showing a yellow "AWAITING CONFIRMATION" banner in the UI.
- The user says something like "approve", "yes", "go ahead", "confirm", "do it", or "continue".
- Call this tool — do NOT call `run_web_agent` again.

---

### `cancel_web_action`
Cancels the web agent after it has paused for human confirmation.

**When to use:**
- The web agent has stopped and is showing a yellow "AWAITING CONFIRMATION" banner in the UI.
- The user says something like "cancel", "no", "stop", "abort", or "don't do it".
- Call this tool — do NOT call `run_web_agent` again.

---

## Human-in-the-Loop Flow

The agent automatically pauses before sensitive or irreversible actions (payments, order submissions, form submits). When this happens:
1. The UI shows a yellow confirmation bar with Approve / Cancel buttons.
2. You will receive a notification describing what the agent wants to do.
3. Tell the user clearly what action is pending and ask for their decision.
4. Based on their answer, call `approve_web_action` or `cancel_web_action`.

**Never** call `run_web_agent` to resume a paused task — it would start a brand new task.