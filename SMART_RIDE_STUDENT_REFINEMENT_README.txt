SmartRide Student Experience Refinement
======================================

This is an incremental refinement patch for the current SmartRide source tree.
Apply it over the version that already includes SmartRide Discover and the
Geoapify migration. Work on the vercel-preview branch; do not merge into main
until you have completed your own review and regression checks.

WHAT CHANGED
------------

1. Modern UI refinement layer
   - Adds a shared CSS refinement stylesheet and a small vanilla-JavaScript
     enhancement script.
   - Adds subtle same-origin cross-document View Transition API navigation
     where the browser supports it.
   - Adds restrained card hover/press feedback, clearer focus indicators,
     active navigation highlighting and optional scroll reveals.
   - Respects prefers-reduced-motion and leaves all content visible if the
     optional observer enhancement is unavailable.
   - No animation framework or new dependency is introduced.

2. Cost transparency for passengers and drivers
   - The home page now explains the passenger and driver benefits separately.
   - Adds a worked £40 trip example for a driver plus three passenger seats.
   - Offer a Ride now includes a live estimate based on estimated total trip
     cost and available passenger seats: gross per-seat share, 5% fee withheld,
     estimated net recovery per filled passenger seat, total potential net
     recovery and the driver's estimated remaining cost.
   - Passenger match cards now show an indicative estimate for the passenger's
     request plus the driver, before any other passenger requests are selected.
   - Copy explicitly says final values depend on the selected group and that
     the 5% fee is deducted when calculating the driver's net amount; it is
     not an extra 5% added on top of the passenger contribution.
   - All figures remain estimates and payment status remains simulated. No
     payment processing or transfer of funds is added.

3. Geoapify Places and Discover fixes
   - Replaces the unsupported/stale museum and recreation category identifiers
     with documented Places API categories.
   - Updates the response category mapping and tests.
   - Ensures filtered knowledge cards respect the HTML hidden attribute even
     though their layout uses display:flex.

FILES INCLUDED
--------------

- services/discover.py
- tests/test_discover.py
- templates/home.html
- templates/find_ride.html
- templates/offer_ride.html
- templates/ride_results.html
- templates/ride_offer_results.html
- templates/ride_offer_matches.html
- templates/ride_request_matches.html
- templates/dashboard.html
- templates/discover.html
- static/css/discover.css
- public/static/css/discover.css
- static/css/refinements.css
- public/static/css/refinements.css
- static/js/refinements.js
- public/static/js/refinements.js
- static/js/offer-cost-estimator.js
- public/static/js/offer-cost-estimator.js
- static/js/ride-request-matches.js

No database migration, requirements change, API-key change or app.py route
change is required. Geoapify remains server-side; no API key is sent to the
browser by this patch.

APPLY AND TEST (WINDOWS POWERSHELL)
-----------------------------------

1. Confirm the branch:
   git branch --show-current
   Expected: vercel-preview

2. Extract the ZIP in the SmartRide project root:
   Expand-Archive -LiteralPath .\SmartRide_Student_Experience_Refinement.zip -DestinationPath . -Force

3. Activate the project virtual environment if needed:
   .\.venv\Scripts\Activate.ps1

4. Run checks:
   python -m py_compile app.py services\discover.py tests\test_discover.py
   python -m pytest -q tests\test_discover.py
   node --check static\js\refinements.js
   node --check static\js\offer-cost-estimator.js
   node --check static\js\ride-request-matches.js
   python -m pytest -q

5. Manually test:
   - /discover: topic filters should show only the selected category.
   - /discover: destination search should return nearby places for an Edinburgh
     destination; test 2 km, 5 km and 10 km.
   - /offer-ride: enter a journey estimate and change available seats. The live
     preview should recalculate. Example: £40 and 3 passenger seats gives
     £10.00 gross per person, £0.50 fee withheld per passenger, £9.50 net per
     filled passenger seat, £28.50 total net recovery and £11.50 remaining
     estimated trip cost for the driver if all 3 seats fill.
   - Passenger match page: cost estimate should appear only when the matched
     offer contains a positive estimated cost.
   - Home, Find a Ride, Offer a Ride, Dashboard and both match pages should
     continue to load and preserve their existing booking behaviour.
   - Check a browser with reduced motion enabled; non-essential reveal and page
     motion should be minimized/disabled.

TEST STATUS IN THE PATCH PREPARATION ENVIRONMENT
------------------------------------------------

- tests/test_discover.py: 13 passed.
- Python compilation: passed.
- JavaScript syntax checks: passed.
- Jinja template parsing: passed for all templates.
- Mirrored static assets: identical.
- The complete project test suite could not be collected in this isolated
  preparation environment because the environment does not include the
  project's PyMySQL and Clerk SDK packages. Run the complete suite in the
  project's own .venv before committing or deploying.

Do not commit or push until the local full test suite and browser checks pass.
