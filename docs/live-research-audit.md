# Live research audit — Data Analyst, Bangalore

The December 13, 2026 run is saved under thread `373c43e5-fc6f-4f5c-81fc-3375e96937a7`. The audit used its SQLite checkpoint, validated market brief, and request ledger. It made zero Gemini or Adzuna calls.

## Why the results are partial

The run reached its five-request Adzuna cap at 25 of the target 80 relevant postings. All five HTTP requests succeeded. The next selected page was blocked locally before any HTTP request. The original brief incorrectly described this as a failed provider request. The application now distinguishes local query blocks from outbound failures in history, the report, and its exports.

| Attempt | Completed retrieval | Results | Duplicates | HTTP calls |
| --- | --- | ---: | ---: | ---: |
| 30 days | Data Analyst pages 1 and 2, Business Data Analyst page 1, Data Analytics Specialist page 1 | 157 | 32 | 4 |
| 90 days | Data Analyst page 1 | 50 | 50 | 1 |

The second attempt used its last request on a page that added zero unique postings. It had unsearched titles available. The broadened query selector now offers fresh title and market combinations first. Future searches using the default disabled cache stop at the local cap before another tool-selection call. Provider-reported totals describe individual queries and can overlap across pages and windows. No retry or cache hit occurred during this run. The local ledger has five reservations, 12 remaining for ordinary research, and eight reserved for the interview. Provider-side allowance remains unverified.

## Relevance and skills

The 207 results yielded 125 valid unique postings after removing 82 duplicates. All 125 IDs appeared in the seven completed batch results. The stored evidence accepted 25 and excluded 100. The checkpoint retains each assessed ID and accepted evidence, but the older agent did not save rejected rationale or unverified skill proposals. The audit can confirm that every posting was assessed and identify concrete errors. It cannot attribute all exclusions or derive a corrected relevance rate from the available excerpts.

| Posting | Audit judgment |
| --- | --- |
| Data Analytics Sales Specialist, Google Cloud | False positive. The title identifies a sales role. Data analytics is the product specialism. |
| Data Operation Analyst, Acme Services | False positive. The excerpt describes pipeline development, ETL, and workflow maintenance as the primary duties. |
| Data Management Analyst, Weekday | False positive. The excerpt describes enterprise data governance, architecture and data quality as the primary duties. |
| AML/KYC Management Information and Reporting, State Street | Likely false negative. The excerpt explicitly describes analytics, dashboards and reporting automation as primary work. The request did not exclude regulated domains. |
| Salesforce Data & Reporting Analyst, Cushman & Wakefield | Plausible false negative. The excerpt supports a reporting and analytics role within a specialised platform. |
| Sr. Data Analyst, Stanley Black and Decker | Defensible exclusion. The main duties describe a directed-buy procurement role despite the advertised headline. |

The accepted set otherwise includes clear matches such as Senior Data Analyst and Analyst, Data & Insights. Many exclusions had plainly different engineering, product management or business requirements duties. Generic headlines and employer boilerplate left other decisions uncertain. All 25 accepted excerpts were 500 characters long. Adzuna documents that its search endpoint returns description snippets. [Adzuna search documentation](https://developer.adzuna.com/docs/search)

The historical skills count of 13 agrees with the saved evidence, but it includes role-label false positives. `Data Analyst` appeared as a skill in five postings. Several accepted excerpts contained an employer introduction or a role label with no explicit candidate requirements. Applying the new quote checks to the already saved skills leaves 10 postings with a surviving skill before any relevance changes. This is a regression check on the old labels. It does not re-extract skills. New runs require description evidence, reject occupation labels as skills, and keep exclusion reasons in assessment checkpoints.

## Compensation and outlook

The saved 8% is two provider-marked employer-disclosed structured ranges divided by 25 accepted postings. Both were annual INR. The ranges were INR 1.10–1.80 million and INR 1.90–2.00 million, with no estimated records. Midpoints of INR 1.45 million and INR 1.95 million yield P25 INR 1.575 million, median INR 1.70 million, and P75 INR 1.825 million under the documented interpolation. The latter range came from the pipeline-focused false positive. Exact arithmetic on the saved report provides no role-specific salary benchmark. The audit left its historical evidence and figures intact. The report shows low compensation confidence and no recommended band.

`Competitive` is the low-confidence baseline triggered below 30 relevant postings. The run had no candidate-supply evidence. Its historical advice to hire swiftly claimed more than the sample supported. New partial and low-confidence runs use recommendation text tied to the verified evidence and explicitly identify inadequate salary evidence.

## Timeline, charts, and exports

The chronology confirms initial assessment, plan approval, two searches with batch assessment, and a partial brief. The historical event log sometimes labelled a future step as active, including search before approval. New timelines record actual LangGraph node starts. Paused clarification and approval remain actionable in Research History. The stored workspace also contained ten failed pre-search runs, including the Texas connectivity failure, with zero job requests. There were no stale queued or waiting sessions to resolve during the audit. Existing restart recovery resumes saved runnable checkpoints. Run one backend per workspace database.

The audit reproduced demand, compensation, skills and outlook from the saved data. The weekly chart resolves to eight postings in the week of November 30 and 17 in the week of December 7. The cohort contains 22 employers across the 25 accepted postings. The report’s evidence IDs, excerpts and stored source URLs resolve to checkpoint rows. This verifies their stored provenance. It does not establish whether a listing still resolves at its external URL. Both export formats use the same Pydantic report, with the corrected explanation for the local block.
