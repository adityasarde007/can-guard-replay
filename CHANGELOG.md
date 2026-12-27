# Changelog

## 0.1.0

First packaged release of the offline simulator.

- Replay periodic schedules up to an exclusive time horizon.
- Inspect per-ID deadline statistics and compare guard widths in SVG.
- Fail automated checks on selected deadline misses.
- Match externally measured response times to the release sequence.
- Protect existing reports and roll back newly created files if export fails.
- Install the optional can-guard and can-guard-compare commands.
- Preserve the original release CSV and default JSON fields.
