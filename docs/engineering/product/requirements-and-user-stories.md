# Requirements and user stories

Use cases (UC-1 to UC-8), business rules and acceptance criteria are stated in the [requirements](../../requirements/REQUIREMENTS.md). Each story names the acceptance criteria that test it:

| # | As a... | I want... | So that... | Acceptance criteria |
|---|---|---|---|---|
| O1 | salesperson | to place an order in plain language | I do not fill in a form | AC-1, AC-2, AC-4 |
| O2 | salesperson | the same order sent twice to be one order | a retry does not double-charge | AC-5 |
| O3 | finance approver | large orders to wait for my approval, decided by someone other than the requester | no one approves their own order | AC-6 |
| O4 | salesperson | a declined payment to release the stock | stock is not stranded | AC-8 |
| O5 | operator | unfinished orders to finish themselves | no order stays half-done | AC-10 |
| O6 | finance analyst | to ask about an order's payment and exceptions | I see the facts | AC-11 |
| O7 | employee | answers to policy questions with sources | I can check them | AC-12 |
| O8 | another agent | read-only stock and order tools | I can use O2C safely | AC-13 |
| O9 | operator | the demonstration landscape to keep stock | repeated scenario runs keep working | AC-19 |
| O10 | salesperson | to see what the assistant understood before I pay | a misread quantity is not ordered | AC-1, AC-3 |

Non-functional: private by default; admission control at 20 in flight. Out of scope: real inventory systems, real payments, a user interface.
