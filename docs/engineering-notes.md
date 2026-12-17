# Engineering notes and failure recovery

This file records concrete build issues and the corresponding fixes. The goal is to be transparent about failure modes, not to present only the happy path.

## 1. Vite / React plugin version conflict

**Symptom:** `npm install` failed with `ERESOLVE`: Vite 6 was selected while `@vitejs/plugin-react@6` declared a Vite 8 peer requirement.

**Root cause:** The dependency was configured as `latest`, allowing npm to choose a plugin major release incompatible with the project's Vite major version.

**Fix:** Pin `@vitejs/plugin-react` to `^4.3.4` in `devDependencies`, which supports Vite 6. The project keeps Vite 6 rather than taking an unplanned major upgrade. The frontend dependency install/build still needs to be run in an environment that can reach the npm registry.

## 2. False bank match caused by amount/date fallback

**Symptom:** A settlement whose UTR had no corresponding bank row could accidentally consume another bank credit with the same amount and a nearby date. That created a false match and hid a missing-credit exception.

**Root cause:** The initial fallback considered amount/date similarity even when the settlement carried a UTR that did not match the candidate bank row's UTR.

**Fix:** Exact UTR is tried first. Amount/date fallback is now allowed only when neither the settlement nor bank row supplies a UTR, and it must yield a unique exact-amount candidate within the date window. Otherwise FinPilot abstains and creates an exception.

**Regression coverage:** The 500-case benchmark includes missing bank credits, duplicated UTRs and look-alike amounts/dates. Tests assert 100% labelled classification accuracy, 100% precision among accepted matches and zero false matches for the generated benchmark.

## 3. Existing local database schema and demo data

**Symptom:** Earlier local installs already had SQLite tables and a smaller synthetic dataset. `create_all()` creates missing tables but does not add new columns to existing tables.

**Root cause:** SQLAlchemy's `create_all()` is not a migration tool for existing table definitions.

**Fix:** A small additive compatibility migration adds the `settlements.utr` and `expenses.source` columns when absent. The seed generator upgrades the old smaller demo dataset but only clears rows tagged as `demo`; imported and Razorpay-sourced payments are preserved by the Reset Demo action.

## 4. AI uncertainty and data availability

**Design decision:** Financial arithmetic and match decisions remain deterministic. The optional LLM is restricted to explaining evidence for an individual exception. It is instructed to abstain when records are insufficient and cannot initiate money movement. Without an AI key, a local evidence-based explanation remains available.

**Reason:** A model-generated guess must never turn an uncertain settlement into an accepted match or a claimed fraud event.
