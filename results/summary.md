stamp: {'code': 'a22ad9a0b9f1d299', 'infrahub': '1.12.6', 'tofu': 'OpenTofu v1.13.11'}  (warm-up runs dropped: 1)

| N | ok | failed | propose | checks | merge | regen | deploy | apply | total_to_applied | dns_visible |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 7 | 0 | 3.3 (2.0-8.0) | 23.2 (15.9-32.8) | 6.7 (5.6-8.2) | 7.1 (5.2-8.2) | 2.5 (1.9-4.4) | 2.1 (1.5-3.5) | 41.7 (31.0-58.2) | 0.0 (0.0-0.0) |
| 10 | 7 | 0 | 3.5 (2.3-5.4) | 22.6 (19.4-24.1) | 6.8 (4.6-9.5) | 8.4 (5.6-10.6) | 2.6 (2.2-4.4) | 2.0 (1.7-3.9) | 44.2 (38.2-48.4) | 0.0 (0.0-0.0) |
| 100 | 7 | 0 | 6.8 (5.7-11.7) | 22.8 (20.3-29.4) | 8.2 (6.8-9.6) | 7.7 (5.4-10.8) | 3.5 (3.3-5.4) | 3.1 (3.0-4.8) | 50.1 (44.8-60.3) | 0.2 (0.1-0.2) |

cells: median (min-max) seconds

validators seen (label, conclusion, count):
  Artifact Validator: zone_terraform | success | 22
  Data Integrity | success | 22
  Repository Validator: lab-dns | success | 22
  Schema Integrity | success | 22
