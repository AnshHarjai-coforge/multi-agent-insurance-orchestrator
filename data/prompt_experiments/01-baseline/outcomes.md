| scenario | expected | outcome of each run | matched | review flags | rejected items |
|---|---|---|---|---|---|
| SCN-01 | APPROVE | APPROVE, APPROVE, APPROVE | 3/3 | 0 | 0 |
| SCN-02 | DENY | DENY, DENY, DENY | 3/3 | 5 | 1 |
| SCN-04 | REFER | REFER, REFER, REFER | 3/3 | 4 | 1 |
| SCN-07 | APPROVE | APPROVE, APPROVE, REFER | 2/3 | 1 | 1 |
| SCN-10 | DENY | REFER, DENY, REFER | 1/3 | 8 | 1 |
| SCN-13 | REFER | REFER, REFER, REFER | 3/3 | 3 | 0 |

Total: matched 15 of 18 runs; 21 review flags; 4 rejected items
