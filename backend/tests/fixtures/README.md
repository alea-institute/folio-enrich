# Test fixtures

`legacy_review_job.json` was generated from commit `2116502684e3138d9a4a8f0b4acf43f4759bc31a`.
The extraction command was `git archive 2116502684e3138d9a4a8f0b4acf43f4759bc31a backend/app/models | tar -x -C "$fixture_scratch"`.
From the extracted `backend`, with an empty `app/__init__.py` to ensure the archived package was imported, the previous test's generator loaded `review_sets/synthetic_force_claim.json` and applied the revision-one `force` swap.
It emitted `sys.stdout.write(job.model_dump_json(indent=2))` to match the historical job store's persisted bytes.
