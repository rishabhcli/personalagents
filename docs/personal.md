# Beehive Bureau on your Mac

Personal mode uses the local Aside memory connection, the Mac’s on-device language model for general briefs, and explicitly enrolled accounts. It needs a running Mac with Aside connected. Keep this dashboard on loopback. Anyone with access to your local user session is inside the trust boundary.

## Start and check

Run `uv sync`, then use the following from the project root.

```sh
uv run python -m personalagents.bureau.cli personal status
uv run python -m personalagents.bureau.cli personal connect github YOUR_LOGIN
make personal
```

Enroll GitHub only once. The active `gh` login must use the OS keyring. General briefs need Apple Intelligence and Xcode command line tools with Foundation Models. The GitHub checklist and bill search also work without a language model.

Open [Beehive Bureau Live](http://127.0.0.1:8800/). Send goals and approvals by direct iMessage from the configured approver. The site is read-only. Use `uv run python -m personalagents.bureau.cli serve --personal --no-photon --db runs/imessage-service.db` to browse saved history with message intake off. Public URLs, tunnels and email intake are disabled for personal mode.

## What to ask

Try “What should I tackle tomorrow? Give me the top three.” Then text “Turn the first one into a test plan and draft a note for the reviewer.” Beehive Bureau checks current GitHub data again, identifies the selected pull request and sends the plan, draft and direct link by iMessage. The draft stays in your conversation and private report. Beehive Bureau never posts it to GitHub.

Selections stay in memory for an hour after the last successful request and clear when the service restarts. Only the owner's thread can use the enrolled accounts, personal notes and private results. Additional member phones can use explicit `DEMO` requests.

| Request | What happens |
| --- | --- |
| “Prepare a checklist for my current project” | Aside searches across its Markdown collection. The on-device model uses passages from up to five matching notes to produce a private draft with a source list. |
| “Look through my email for bills” | Beehive Bureau looks for historical billing terms near amounts or due signals in up to 24 matching notes. It quotes clues in a private checklist. Every match requires live inbox verification. Compare the latest provider statement with recent receipts to confirm the balance. |
| “What on GitHub is worth tackling tomorrow?” | Beehive Bureau checks the pinned login and numeric account ID, reads open assignments, requested reviews and authored work, and checks pagination totals. It compares assignments with the pull requests that close them, their descriptions, latest comments and retest results. The paired iMessage conversation receives the recommendation and direct GitHub links. The activity log stores only a count. Independent Notte workers check the public pull requests in parallel. Add “API only” to skip the browsers. |
| “STATUS” or “WHY” by iMessage | Get progress or a summary of recent checks. Private report contents stay on the Mac. |
| “DEMO Pay my power bill” | Explicitly enter the existing simulator. Demo requests use its regular cloud model, approval, logging and tracing paths. Keep personal details out of these requests. |

## Watch browser checks

The right panel shows a [grid of Notte browsers](../artifacts/parallel-browsers.png). Select any page to follow it, then choose **All pages** to return. Each worker opens one signed-out cloud session. A broad review checks public pull requests in order of recent activity. A focused follow-up checks the selected work. The default limit is 20 simultaneous sessions. Set `BUREAU_MAX_BROWSERS` to lower the limit or use zero to disable browsing.

Workers reuse their own sessions for overflow and close them when finished. The dashboard keeps stills of pages whose title, number and open or draft status match the GitHub response. Each run allows up to 90 seconds for the public checks. If a page is unavailable, the other checks continue and the authenticated GitHub results remain available. Private pull requests, login sessions and browser controls stay out of the grid.

## How the team reviews a result

The live service starts the review machines alongside local data collection. Reviewers receive counts after local verification. At full capacity the hive has 22 agents. Astra coordinates three Sol branches. Each Sol supervises two Luna workers. Each Luna assigns two different checks to GLM-5 on Bedrock and waits for both results. GLM-5 ends the branch. Specialist slots are reused as checks finish. Astra summarizes the three findings and the next decision. **Team findings** groups the workers and checks under their branch. Each bee takes its name from the assignment. **Computers** shows the model, machine and recorded actions.

Only a fixed task category and integer counts go into the review, along with the reviewers’ own status updates. The VMs receive no account access, private queries, note passages, GitHub titles, URLs or report text. Traceroot gets run, VM and model usage metadata. Aside search, synthesis, the approved GitHub CLI and report storage stay on the Mac. The public Notte check is optional and only opens public pull request URLs. If a provider fails, the dashboard identifies the gap and keeps the private report available.

The review uses the existing smol setup and the OpenAI and Bedrock keys. Set `BUREAU_MAX_SPECIALISTS=0` to disable specialist calls. On a route verified to support high effort set `BUREAU_GLM_HIGH_VERIFIED=1`. Otherwise GLM-5 uses the provider default.

**Computers** also supports simulation runs. The simulator uses its own agents and headless machines. Active Notte demo browsers appear while they are attached. Private sign-in windows and their access URLs stay out of the dashboard.

Expand **Full report** to read a completed result inside Beehive Bureau Live. The local site fetches it separately from the status feed and clears the view when you collapse it or switch tasks. The underlying files live under `~/Library/Application Support/Bureau Personal/`. Reports are local Markdown files, readable by your OS user. They can contain sensitive excerpts. Delete them there when you no longer need them. Local account grants in that folder are JSON references. No passwords, cookies or GitHub tokens belong in those files.

## Account controls

```sh
uv run python -m personalagents.bureau.cli personal sites
uv run python -m personalagents.bureau.cli personal connect notte ALIAS
uv run python -m personalagents.bureau.cli personal login ALIAS
uv run python -m personalagents.bureau.cli personal disconnect ALIAS
uv run python -m personalagents.bureau.cli personal disconnect github
```

For a supported site, create a dedicated Managed Auth connection in Notte for just that account. Use a separate alias per account. Type the connection ID in the hidden terminal prompt. Beehive Bureau checks that the reference exists in the workspace before saving it. The login command asks Notte to verify that single connection with recording and session logging off, then closes the browser. The only permitted action for these connections is sign-in verification. No account is enrolled automatically. Disconnecting removes the local grant. Revoke provider access separately in Notte or GitHub if desired.

Beehive Bureau restricts GitHub to fixed read queries. The existing CLI credential can retain wider permissions outside Beehive Bureau. Aside notes, titles and model output cannot choose API operations, grant access or submit changes. Personal prompts are held in memory until the job completes. The queue records a generic task label, an opaque ID, status and team activity. If the service stops during a personal task, a new request is needed. Finished files remain on the Mac.
