# Page timing

Measured 24 Dec 2026 against https://headwind.theintelligence.company/ in clean headless Chrome (Playwright, 1280x900,
device scale factor 2.5, fresh browser context per run, three runs, 3 s idle after load). A MessageChannel
heartbeat summed main-thread blocks longer than 50 ms.

| Run | Load event (ms) | DOMContentLoaded (ms) | First contentful paint (ms) | Transfer (KB) | Requests | Main-thread blocked (ms) |
|-----|-----------------|-----------------------|-----------------------------|---------------|----------|--------------------------|
| 1   | 603             | 567                   | 1548                        | 439           | 14       | 438                      |
| 2   | 521             | 488                   | 508                         | 439           | 14       | 379                      |
| 3   | 567             | 539                   | 544                         | 439           | 14       | 242                      |

The first run's first contentful paint includes a cold connection.
