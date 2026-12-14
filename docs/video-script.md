# Demo video script

About 3 minutes. **SHOW** is what's on screen. **SAY** is what you read. Numbers in [brackets] depend on the run, so read them off the screen.

Before recording: restart `make personal`, run `make site`, open http://localhost:3000, press **Reset** on the dashboard once, then go back to the landing page.

---

## 1. Opening (landing page)

**SHOW** The landing page.

**SAY**
This is Beehive Bureau. It's a personal agent you text from your phone. It doesn't work alone. It runs a whole team, and every agent on that team lives in its own sealed virtual machine.

**SHOW** Click **Dashboard** in the top right.

**SAY**
This is the live dashboard. Right now it's empty. Nothing's running.

---

## 2. Send the GitHub request

**SHOW** Your phone, or iMessage on the Mac. Type and send:

> Go through all my open GitHub work and rank what I should tackle tomorrow.

**SAY**
I'm texting it the way I'd text a person. "Go through all my open GitHub work and rank what I should tackle tomorrow."

**SHOW** Back to the dashboard. It switches to the new task on its own.

**SAY**
The dashboard picked up the message and switched to it. First it checks my GitHub account through the GitHub CLI: what's assigned to me, what's waiting on my review, which builds are failing.

---

## 3. The team spawns

**SHOW** The hive filling with bees.

**SAY**
Now the team shows up. Astra is the lead. She hands the work to three captains, and each captain hands it to two workers. Each worker gets two independent checks. That's 22 agents.

There's one rule here: any agent that hands off work hands it to at least two others. Nobody's finding goes unchecked.

**SHOW** Click one bee to show its assignment.

**SAY**
Each one has its own job. This one is looking at [read the bee's name and task].

Every one of these is a separate smol microVM. The agents never see my private GitHub data. They only get counts, like how many builds are failing or how many reviews are waiting, and they report back through one gateway.

---

## 4. The browsers

**SHOW** The sidebar, **Evidence & decisions**, with Browser 1 live.

**SAY**
While the team works, Notte opens real browsers. They're signed out, so they only see what the public sees. This one is the lead browser, on a pull request right now.

**SHOW** Click **All [N] browsers**. The Computers view opens.

**SAY**
Here's everything at once. First the computers, one per agent. Then the browsers. There are [N] of them, and each one has a different pull request open.

**SHOW** Scroll slowly through the browser cards. Click the enlarge button on one.

**SAY**
Each browser checks that the page really says what the GitHub API told us: same title, still open or still a draft. When it matches, the browser saves a screenshot as proof. These browsers can't click or submit anything. They're only allowed to load that one page.

---

## 5. Verified, then the reply

**SHOW** The sidebar as steps turn green. Wait for **Complete**.

**SAY**
The task doesn't count as done until it's actually finished. The planner waits for every team to report back. Then a verifier checks that every open item appears in the checklist exactly once. If any parent agent is missing a child's result, it's marked incomplete. It doesn't make up an answer.

**SHOW** The iMessage reply on the phone.

**SAY**
And here's the text back. It tells me what to do first and why: [read the first line of the reply].

**SHOW** Open **Full report** on the dashboard.

**SAY**
The full checklist stays here on my Mac, ranked, with links.

---

## 6. A personal request

**SHOW** Send a second text:

> Any bills coming up this month? Check what I might owe, what autopay covers and which receipts I already have.

**SAY**
Now something personal. "Any bills coming up this month?"

**SHOW** The dashboard resets and shows the new task.

**SAY**
The dashboard cleared and moved to the new request. This time it searches my own notes for bills, like amounts, due dates, autopay and receipts. Then a new team of 22 reviews what it found: one group finds the clues, one checks the statements and one looks at past payments.

There are no browsers this time, because my notes never leave this Mac.

**SHOW** The reply on the phone.

**SAY**
It's careful about what it claims. It calls these possible bills, not debts, and it tells me which statement to check before I pay anything.

---

## 7. Close

**SHOW** Press **Reset** in the lower left. The empty hive comes back.

**SAY**
So that's it. You text it, a team of agents does the work in sealed machines, real browsers check the evidence, and nothing counts as done until it's verified. It's built on smol machines, Notte, Photon for iMessage and traceroot for the traces.

Thanks for watching.

---

## If something goes slow

Lines you can say while you wait:

- "Each of these agents is booting its own machine. That takes a few seconds."
- "The browsers are starting up in Notte's cloud. Each one gets its own session."
- "It won't text me back until every team has reported in."
