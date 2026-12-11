# V3 validation

## Executed in the build environment
- Python source syntax and JavaScript syntax checks.
- Browser fixture checks of the actual templates, CSS and JavaScript: login form right on desktop, password reveal, live CPU-rendered 3D geometry advancing between frames, centered spinner during mocked fetch, successful page content replacement and loader removal, infinite-scroll append and search reset, history Back, HTTP 503 error recovery and assessment answer counter.
- Local Chromium did not expose WebGL. The live Canvas2D fallback was exercised, not the hardware WebGL path.
- The backend, models and migrations are retained from V2. The earlier build exercised the PDF splitter with all five supplied PDFs and minimal Django stubs; the workbook parser passed three standalone unit tests. These do not establish live application correctness.
- Screenshots are browser fixtures using demonstration data, not a connected production database.

## Outstanding checks
Dependency installation was blocked in the build environment; the Django integration tests, MySQL migration, real HTTP authentication, file delivery and cPanel deployment were not executed end-to-end. Browser navigation checks used mocked HTTP responses; actual VPS network and database latency have not been benchmarked. Run `python manage.py test portal tests` in an isolated test environment, and verify hardware WebGL on a supported browser. No penetration testing, external security review or million-user load test has been performed. Do not treat these checks as a security or performance certification.
