# Office manager bot

A Telegram bot inside this app that follows up on work the way the manager would, by his written rules.
It speaks as "the manager's AI assistant". It never claims to be him or a person.

Staff talk to a bot that runs on **fixed rules only**. No AI model is called from this app and no AI key is
stored in it. The thinking, where wanted, is done by the manager's own Claude, which reads the day from the ERP
and hands back suggestions that wait for his button. See `office_customisation/manager/AGENT_RUNBOOK.md`.

## What it does

| Who | Can do through Telegram |
|---|---|
| Staff | See their own open tasks in order, with the reason for each. See their own hours. Set a task to Working. Mark Done. Report a blocker. Ask for more time. Add an update, photo, document or voice note to their own task. Ask a work question. |
| Manager | Approve or reject by button. Answer a question by replying to it. Save an answer to the playbook by button. Get the evening report. |

Every action runs under that person's own ERP login, so the ERP history shows the real person.

**Waits for the manager's button:** completing work that needs review, changing a due date, changing priority,
reassigning, creating a task, a message from the agent to staff, adding to the playbook.

**Never done by the bot:** contact a client, bank or department. File, sign or pay. Give a tax, GST or legal
position. Decide leave, pay, discipline, ratings or hiring. Delete anything. Show one person another person's
tasks, hours or pay. Deny being an AI.

**When there is no answer** in the playbook or the ERP, the bot says so, asks the manager, passes on his reply
and offers to save it to the playbook. It saves only when he taps Save.

## The day

| Time (set in SLV Manager Settings) | What goes out |
|---|---|
| Plan time | Each person's tasks in order, with reasons, and a card per task with four buttons |
| Follow-up time | A nudge only on tasks that are due or stuck and had no update today |
| Report time | To the manager: what moved, what is stuck, hours against standard hours, decisions waiting as buttons |

It stays silent on non-working days, during a person's leave (Staff Leave), in quiet hours and beyond the
daily limit per person. A person's own requests are always answered.

## Where things are in the ERP

| DocType | Use |
|---|---|
| SLV Manager Settings | Switches, times, limits, the manager's login, webhook buttons |
| Manager Playbook | The manager's rules, edited without code: Priority, How we do it, Definition of done, Standard answer, Tone example, Always ask me |
| Manager Approval | Every request and its decision. Approve / Reject also work from this form |
| Manager Question | Every question and blocker, and the answer given |
| Manager Message | Every message the bot sent, held back or skipped, with the reason |
| Manager Audit Log | Every action, refusal and failure, with the person |
| Staff Leave | Dates on which a person is not to be messaged |
| Telegram Update | Incoming messages, kept 30 days. Sensitive details are masked before saving |

With an empty playbook the bot is at its most cautious: all completed work goes for review and every question
goes to the manager.

## Privacy

- Client and project names are replaced by their ERP codes in everything the bot sends, unless
  "Allow client names" is ticked in the settings.
- PAN, Aadhaar, GSTIN, bank account, IFSC, card numbers, passwords and OTPs are masked before anything is saved
  or sent. If staff type them, the Telegram message is deleted and they are told why.
- The bot token and the webhook secret are stored in Password fields, never in code.

## Going live (nothing here has been done yet)

Do these in order. Steps 2 to 6 change the live site.

1. In BotFather, regenerate the bot token. Put the new token in SLV Notification Settings.
2. Merge the branch to `main` and run the update in Frappe Cloud. This adds the new DocTypes and the
   five-minute check. The bot stays off until switched on.
3. Disable the two pilot Server Scripts, "SLV TG Agent" and "SLV TG Agent Tick". Left on, the pilot's
   daily messages would go out as well.
4. Open SLV Manager Settings. Set the manager's login, times and working days. Tick Enabled. Save.
5. Press **Telegram > Connect webhook to this site**. From this moment Telegram sends messages to the new bot.
6. Link people. A person already linked in the pilot stays linked. For anyone else, open their Notification
   Preference, press **Create Telegram link code**, and have them send the code to the bot from their own phone.
7. Add the first playbook entries.
8. Test on two phones before adding more people.

**To stop it:** untick Enabled in SLV Manager Settings. Telegram messages are then accepted and ignored, and
nothing is sent. **Agent switch off** stops the manager's Claude from adding anything; buttons keep working.

## Tests

`tests/manager_e2e/` holds an end-to-end run for a local test site. Every incoming message
is posted to the public webhook as Guest with Telegram's secret header, as Telegram does, and a stand-in server
records what the bot sends. Not yet done: a run on two real phones, and a browser check of the form buttons.
