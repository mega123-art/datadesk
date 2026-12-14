"""Evaluation (blueprint 7.14): the benchmark registry, and later the scenario runner,
evaluators and reports.

Ownership: benchmark scenarios, their answer keys and splits, and evaluation results.
No system domain may import this package: the system must never be able to reach an
answer key (7.14 §11.4). Evaluators judge with their own logic, never the memory
system's matching code (7.14 §13: no circular evaluation).
"""
