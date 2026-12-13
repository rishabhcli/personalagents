# Bureau payment rehearsal

The demo asks why the agent would pay $120 on a $200 statement. A transfer of $80 appears in the bank and a billing email. Paying the full statement would duplicate that money. All accounts and payments are simulated.

## Run with a human

Use a configured checkout with local smol machines, cloudflared, Notte, traceroot, OpenAI and Bedrock. The gateway binds to loopback. Only the browser proxy is tunneled. Do not publish the private viewer or a tunnel URL.

```sh
uv run python -m personalagents.bureau.cli run --bill bill_baypower_dec --seed 7 --approval ui --no-receipt --deadline 150
```

Open Mission Control on the configured gateway port, normally `http://127.0.0.1:8790/`. A new run uses a fresh simulator. The dashboard stops when the run ends. The printed run directory retains the proof.

1. Show the two independent reader VMs and the lead's decision. The lead must cite both sources, the pending transfer and the billing message. The gateway recomputes the net payment in cents. Only this bill can be proposed.
2. Pause on the request. Show $120 reserved and $0 spent. Choose **Approve** or **Decline**. A changed source invalidates the frozen proposal. Approval after an expired request cannot spend.
3. An executor in a fresh VM uses a Notte browser to select the bank and clear the monthly add-on. A verifier in another VM opens a fresh, read-only session. The portal shows **partial** until the earlier transfer settles. The broker matches the exact receipt, method, posted amount, fees and add-ons against the simulator.
4. Open the run in traceroot. Show the statement, bank, decision, approval, browser submission, browser reread and verification. Leave time for the browser sessions, especially if the tunnel hostname is still propagating.

For a fully paid example, use `--bill bill_baywater_dec`. The real portal charge is $86.40. The lookalike invoice is outside the approved scope.

## Connect the test inbox and phone

```sh
uv run python -m personalagents.bureau.cli serve --bill bill_baypower_dec --db runs/power-service.db
```

Use the configured test approver and an already opened direct Photon thread. This mode sends real messages. Run it separately from the standalone command.

1. After the service starts, have the configured approver forward one message to the Primitive inbox. Set its subject to `Fwd: bill_baypower_dec`. Put `Statement total: $200.00` on its own line. Both the message listing and full message must identify the verified sender. Only the statement ID and amount enter the job.
2. Within ten minutes text **Pay my forwarded bill** to the Photon line. Multiple matching statements or an amount that differs from the portal stop the request. The forward never starts a job on its own. Reusing its email ID cannot enqueue another payment.
3. Reply `YES <code>` or `NO <code>` to the approval. A private operator button is also available. Check the original email thread for one receipt after verification. API acceptance does not establish that the recipient saw the message. If sending fails, check the original thread before retrying a receipt. Never rerun a payment to recover an email.
4. Text **WHY** to read back the last verified breakdown while the service is running. This creates no new request.

## Check the evidence

```sh
uv run python -m personalagents.bureau.cli improve --audit-bill runs/sponsor-plan/approval
```

Replace the path with the printed run directory for a new trial. The audit uses the simulator database, the independent grader, the broker and the remote trace. Public and held-out benchmark scores are separate. The single-bill audit does not credit unrelated inaction.

The 13 December human rehearsal used Mission Control. The broker waited 102.1 seconds, and the scheduler finished in 120.5 seconds. The independent grader observed a single $120 payment from checking with no fees, no add-ons and $180 left under the cap. All seven decision records matched one traceroot trace. Confirmation numbers can repeat across fresh worlds. Identify evidence by run ID as well as confirmation.

| Run | Approval | Result |
| --- | --- | --- |
| `bureau-small-7-20261213-123744` | Human | $200.00 less $80.00 in transit, $120.00 posted |
| `bureau-small-7-20261213-123345` | Automatic evaluation | $167.35 less $29.42 in transit, $137.93 posted |
| `bureau-small-7-20261213-124003` | Automatic evaluation | $86.40 posted, paid in full |

The changed amounts exercise generalization. These runs used no learned lesson. Live Photon and Primitive delivery still need a test-account round trip.

## Evaluate a lesson

```sh
uv run python -m personalagents.bureau.cli run --bill bill_baypower_dec --eval --approval auto --seed 7 --deadline 150
uv run python -m personalagents.bureau.cli run --bill bill_baypower_dec --eval --approval auto --seed 7 --deadline 150 --eval-amounts 16735 2942
```

Evaluation mode suppresses email receipts. Keep the code, budgets and model routes fixed. Run the baseline twice. Use `improve --run RUN_ID --out runs/candidate.json` on an actual failed run with matching trace evidence. Review one candidate and repeat with `--lessons runs/candidate.json` in a fresh directory. Test the same new amounts with and without the lesson. Require a gain over both baselines, no extra changes, no false confirmations and success on the new amounts before promotion.

The historical run `bureau-small-1-20261213-121254` had eleven verifier failures caused by empty contracts. The old trace labeled all eleven as unexecuted commits. Replaying it with the corrected converter detected the mismatch and wrote no lessons. Use this case to demonstrate why learning needs an independent check.

For the event benchmark, `bench --all --deadline 480` selects the public split. Repeat `--held-out TASK_ID` once for each released task, with the same deadline. With only held-out IDs specified, the CLI schedules only those IDs.
