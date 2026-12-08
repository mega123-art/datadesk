"""Harness domain — owns agent execution (blueprint 7.10, L13789–15980).

State owned here: runs, execution-loop state, checkpoints, tool contracts
and registry entries, budgets, approvals, trace events.

The harness coordinates reasoning and tool *proposals*; a trusted application
component authorizes and executes (control/execution split, L68387–68440).
Run state is working state — it is not business memory (L68478).

May import: datadesk.shared, pydantic. Never: other domains, infrastructure.
"""
