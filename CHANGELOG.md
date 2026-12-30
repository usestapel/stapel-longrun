# Changelog

## Unreleased

- `heavy`: the time cap is one hour by default, was 15 minutes: a cold build of a
  large project was cut off. The message at the cap says how to raise it.
- `heavy` and `gradle-slot` inside a command that already holds a place run at
  once. Before, the inner one queued and kept the outer place idle.

## 0.1.0

- `longrun`: start, wait, status, stop, list; a Python module with the same calls.
- `heavy` and `gradle-slot`: a first come, first served queue for one machine.
